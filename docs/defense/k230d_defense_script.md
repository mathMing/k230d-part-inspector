# 正点原子 DNK230D 零件几何特征与 AI 综合质检仪（v6.0）—— 标准化答辩口播讲稿与硬核源码 Q&A 实录

> **文档定位**：配套 `18` 页 16:9 XeLaTeX 答辩讲义（[`docs/defense/k230d_defense_slides.pdf`](k230d_defense_slides.pdf)）与 `120.13s` 1080p 有声全链路仿真视频（[`docs/defense/k230d_defense_demo.mp4`](k230d_defense_demo.mp4)）。  
> **数据与源码约束**：本稿全部指标严格对齐 [`eval_report.json`](../../k230d_ai/out/eval_report.json)、[`uni16_calibration.json`](../../k230d_ai/out/uni16_calibration.json)、[`local_test_results.json`](../test_report/local_test_results.json)、[`wsl_kmodel_results.json`](../test_report/wsl_kmodel_results.json)、[`browser_eval_results.json`](../test_report/browser_eval_results.json) 与 [`案例2.docx`](../../案例2.docx)；全部路径、符号名、行号区间与代码片段均与仓库现行源码逐字核验一致。

---

## 第一部分：18 页答辩 PPT 逐页口播讲稿与实操演示节奏（7～8 分钟标准版）

### 整体时间分配与演示节奏总表（总计 `7 min 30 s`）

| 章节区间 | 对应幻灯片 | 建议耗时 | 核心讲述主线 | 实操 / 媒体演示切入点 |
| :--- | :---: | :---: | :--- | :--- |
| **一、开场与硬约束破局** | Slide 1 – 3 | `50 s` | 亮明 4 大核心指标与 DNK230D 128 MB 端侧约束 | 翻页节奏明快，在 Slide 3 点出 `3.90 MB` 可用堆与 `70 px` ROI 偏移痛点 |
| **二、任务对标与数据工程** | Slide 4 – 7 | `80 s` | 规定 1～5 与 F2-1～F2-3 100% 达成 + 16 域退化增强 | Slide 6 指明 `30` 样本光偏集 + `16` 工业域 `8,689` 原图 / `1,614` 掩码 |
| **三、端-边协同与模型指标** | Slide 8 – 11 | `95 s` | 硬件零拷贝 + 四模型矩阵 + `TriTask 100%` + `Uni16 96.05%` | Slide 10 强调四代消融划痕归零→`100%`；Slide 11 讲清 `α_d/τ_d` 零重训校准 |
| **四、五层验收与物理边界** | Slide 12 – 13 | `55 s` | `26/26 PASS`、`DIV=2` 3× 加速、故障回归与诚实边界 | Slide 13 主动披露未接物理 `COM9`，展示 5 层等价验证闭环 |
| **五、有声仿真与工作台实操** | Slide 14 – 16 | `120 s` | `120.13s` 8 工况仿真 + `:8090` 实时 3D/WASM + 真机映射 | **核心实操**：选播 `k230d_defense_demo.mp4` 关键章节 + 切 `:8090` 现场实演 |
| **六、开源交付与总结 Q&A** | Slide 17 – 18 | `50 s` | 三大 XeLaTeX 文档、一键复现命令与致谢收束 | 停留 Slide 18 承接评委技术追问 |

---

### 逐页口播讲稿（Slides 1–18）

#### Slide 1 · 封面：`正点原子 DNK230D 零件几何特征与 AI 综合质检仪`（`0:00 – 0:15`）
> **口播稿**：各位老师好！我汇报的课题是面向正点原子 **ATK-DNK230D（128 MB DDR3L）** 开发的《零件几何特征与 AI 综合质检仪（v6.0 全栈闭环版）》。本系统将传统可解释几何视觉、K230 KPU INT8 四模型引擎与上位机 Web ONNX WASM + Three.js 3D 数字孪生深度打通，实测完成五层 **26/26 项**全栈验收，`TriTask INT8` 达成 **100.0%**，`Uni16` 全 16 工业域经分域校准达 **96.05%**，前端几何评测提速至 **51.5 ms（3.15×）**。

#### Slide 2 · 答辩提纲：`七大核心板块 · 从硬件约束到全栈闭环验收`（`0:15 – 0:28`）
> **口播稿**：本次汇报分为四个部分：首先对标老师《案例2》全部规定与自由发挥要求及 128 MB 端侧硬约束；其次介绍 30 样本光偏集与 16 工业域的数据增强工程；随后拆解端-边协同架构、四模型实测指标与五层 26/26 测试验证；最后通过 8 工况有声全链路仿真、3D 工作台实操与真机部署设计完成闭环演示。

#### Slide 3 · 课题背景与硬约束：`课题背景与 DNK230D 128 MB 端侧四大硬约束`（`0:28 – 0:50`）
> **口播稿**：产线目检有三个典型痛点：纯几何算子看不出划痕/色斑/翻转；强弱光与歪斜双倒角导致误报；脱机断网容易丢失缺陷档案。落地到 DNK230D 128 MB 开发板，我们直接面对四大硬约束：
> 1. MicroPython 可用堆仅约 `3.90 MB`，多路 VB 缓冲直接爆栈；
> 2. CanMV 在 `RGB565` 非零 $x$ 偏移下调用 `copy(roi)` 会产生约 `70 px` 右偏；
> 3. `.kmodel` 需压在 `1,536 KB` 红线内且禁用动态上采样；
> 4. 高频写 SD 卡易触发 `EIO` 花屏熄屏。  
> 我们的破局方案是：整帧 `2×2` 池化压成 `76 KB` 灰度消除偏移、静态算子蒸馏、以及 `HybridSafeArchive` 双模容灾。

#### Slide 4 · 对应老师要求(一)：`《案例2.docx》5 项规定任务 100% 对标`（`0:50 – 1:15`）
> **口播稿**：对照《案例2.docx》的 5 项规定任务：
> 1. **轮廓实时叠加**：在 `320×240` 灰度图运行 `EDGE_CANNY` 并半透明叠加回 `640×480` LCD；
> 2. **轮廓量化判废**：`find_blobs` 求解面积与周长，超公差自动触发 `AREA_NG / PERIM_NG`；
> 3. **缺料定位**：通过质心与主轴旋转配准配合 `0.85×` 门控差分定位 `DEFECT_LOC` 红框；
> 4. **直线棱边完整性**：`find_line_segments` 做 `3 px` 共线合并判缺边，并在 v6.0 新增 `compute_edge_straightness()` 检出 `11.0 px` 折弯同时屏蔽平直双倒角误报；
> 5. **节拍显示 + 留证**：`921600 bps` 串口回传流水台账与 `_3d.json`，脱机自动切换 20 张环形存储。

#### Slide 5 · 对应老师要求(二)：`自由发挥 F2-1~F2-3 与七大扩展创新`（`1:15 – 1:35`）
> **口播稿**：自由发挥三项指标均超额达标：**F2-1** 联合圆度、长宽比与直线度，在 20 样本和 8 PNG 双基准上一致率均达 **100.0%**（考核线 $\ge 95\%$）；**F2-2** 自适应光照补偿在 `-65` 至 `+65` 光偏下实现 **0 误报**；**F2-3** 实现 `P00001` 断电续号与 UTF-8 BOM CSV 全程追溯。此外，我们还完成了位姿配准、TriTask 蒸馏、Uni16 分域校准、PatchCore v4 冷启动、双模容灾、画廊微调闭环与 Web 3D/WASM 七大扩展创新。

#### Slide 6 · 数据集介绍(一)：`30 样本几何光偏集与全 16 工业域`（`1:35 – 1:52`）
> **口播稿**：数据集分两层：本机几何层采用 `30` 张 `400×300` PNG 覆盖 `-75` 到 `+75` 光偏与五类几何缺陷，并配合 `20` 场景无头基准；端侧 AI 层拉取了 MVTec AD 全 15 类及 `KolektorSDD2` 共 **16 个工业域**，总计 **8,689 张真实原图**（L4 训 `7,166` / 留出 `1,523`）和 **1,614 张像素级 GT 掩码**。

#### Slide 7 · 数据集介绍(二)：`物理退化模拟、对齐合成与手性保护`（`1:52 – 2:10`）
> **口播稿**：针对开源高清图与实机镜头的差异，我们做了四项数据工程：第一，面向 `train/good` 构造 **366 张**与 `28×28` 掩码严格对齐的划痕、色斑与 Perlin 合成异常；第二，`apply_gc2093_degradation()` 以 `25%` 概率注入 Gamma 炫光与传感器噪声；第三，`gpu_batch_augment()` 做 $360^\circ$ 纯旋转时**严禁水平或垂直镜像翻转**，保护金属螺母正反丝印手性以免破坏 `flip` 判别；第四，支持网页画廊复核导出 `custom_board` 增量扩充。

#### Slide 8 · 系统端-边协同架构：`系统端-边协同架构与 K230D 硬件极限压榨`（`2:10 – 2:32`）
> **口播稿**：系统架构上，板端 **1,937 行**固件负责实时检测，通过 `921600 bps` USB-CDC 输出 `__PC_ARCHIVE__` 单行文本帧；宿主机 `server.py` 经标准库手写 `RFC 6455` WebSocket（实测 Ping-Pong `0.25 ms`）推向 Vue 3 + Three.js 前端。端侧我们做了三层压榨：全帧 `mean_pooled(2,2)` 与可选 `Sensor.CHN1` `224×224 RGBP888` 零拷贝直喂、`ulab.numpy` 矢量化压缩 `784 B` 热图，以及 `GPIO42/43` `80 ms` 非阻塞 PLC 脉冲剔除。

#### Slide 9 · 端侧 KPU 四模型矩阵：`端侧 KPU 四模型矩阵与 ResNet50 异构蒸馏`（`2:32 – 2:55`）
> **口播稿**：我们在端侧部署了四款 `nncase 2.9.0` 模型，体积均在 `761.83` 到 `867.86 KB` 之间，远低于 `1,536 KB` 红线。主力 `part_cls_tritask.kmodel`（`776.13 KB`）由 `ResNet50` 教师网络蒸馏而来，采用全静态分解池化，单次前向同步输出二分类 `[1,2]`、5 细类 `[1,5]` 与 `[1,1,28,28]` 空间热图；同时配套 16 域 `part_uni16.kmodel`、零样本 `patchcore_feat.kmodel` 与产线微调 `part_cls_custom.kmodel`。

#### Slide 10 · 目前效果与指标(一)：`四代消融、TriTask 100% 与 PatchCore v4`（`2:55 – 3:20`）
> **口播稿**：从四代消融图可以清晰看到演进效果：`Exp1 TinyPartNet` 偏斜严重（Overall `83.3%` 但 `good` 仅 `14.3%`），`Exp2 MBV2-T14` 灰度降采样抹平了细微划痕（划痕召回 `0.0%`），`Exp3 MultiScale` 升至 `97.2%`（划痕 `85.7%`），最终 **`Exp4 TriTask INT8` 在 `nncase` 仿真器上实现二分类、5 细类与划痕三项 `100.0%`，Pixel-AUROC `0.9988`，余弦相似度 `0.9992`**。`PatchCore v4` 也使 `bottle` 达到 `1.0000`、`metal_nut` 达到 `0.9980`。

#### Slide 11 · 目前效果与指标(二)：`v6.0 Uni16 全 16 域分域校准 92.49% -> 96.05%`（`3:20 – 3:45`）
> **口播稿**：多域统一模型 `part_uni16.kmodel` 在 `759` 帧 INT8 仿真上的原生 `@0.50` 准确率为 `92.49%`。我们在 v6.0 提出**零重训分域得分融合校准**：将分类头概率 $p_{\text{ng}}$ 与 $28\times28$ 热图峰值按分域权重 $\alpha_d$ 融合，配合分域阈值 $\tau_d$ 固化进固件常量表，使全 16 域 INT8 准确率跃升至 **`96.05%`（`729/759`，5 折交叉验证 `93.68%`）**，其中 8 个域达到 `100.0%`，难点域 `capsule` 提升 `+15.0%`、`screw` 提升 `+10.42%`。

#### Slide 12 · 测试效果(一)：`五层 26/26 PASS 与 DIV=2 3× 加速`（`3:45 – 4:10`）
> **口播稿**：我们构建了从底层固件到真实浏览器的五层自动化验收体系，**26 项测试全部 PASS**：L1 固件 `5/5`、L2 网关/WS `9/9`、L3 微调 `1/1`、L4 WSL2 `nncase` 仿真 `5/5`、L5 Chromium E2E `6/6`。在前端性能优化上，将 `visionEngine.js` 对齐端侧 `DIV=2 (420×324)` 网格并引入离屏缓存，20 样本基准耗时从 `176.3` 降至 **`62.2 ms（2.83×）`**，外部 8 PNG 降至 **`51.5 ms（3.15×`，纯 JS 仅 `40.6 ms`）**，均保持 **`100.0%`**。

#### Slide 13 · 测试效果(二)：`四大工程故障归零与物理 COM9 诚实边界`（`4:10 – 4:40`）
> **口播稿**：汇报中也诚实列出工程故障回归与测试边界：我们排查解决了旧进程 `PID 13116` 占端口、UI 按钮对比度偏暗、高分画布瓶颈以及早期 `mvtec_ok_01` Canvas 缩放误报（通过无边框直传与 `ngThresh=0.65` 归零）。同时客观说明：测试当日宿主机仅检出 `COM3~COM8` 虚拟蓝牙串口，**未物理接入 `COM9` 开发板**；但全部固件算子与 `.kmodel` 二进制均已通过本机 Mock 硬件单测、串口帧协议回环与 `nncase 2.9.0` 指令级仿真完成同等效力闭环验证。

#### Slide 14 · 系统演示(一)：`端-边全链路 8 工况有声仿真验证`（`4:40 – 5:45`）
> **口播稿 + 媒体演示操作**：下面进入系统演示环节。我们录制了 **`120.13` 秒、`6.71 MB` 的 1080p H.264+AAC 有声全链路仿真视频**（`docs/defense/k230d_defense_demo.mp4`），同步配以中文语音讲解与底部实时字幕，完整复现 8 个工业工况。
> - **实操指令（演示节奏建议）**：
>   1. 切出播放 `k230d_defense_demo.mp4`（或展示 `demo/index.html` 章节跳转）：重点播放 **Ch.2（`-65/+65` 光偏面积漂移 `<0.04%`）**、**Ch.4（缺角红框 + `11.0 px` 直线度折弯触发 `GPIO42 80 ms` 气阀脉冲 + `P00001` 流水号）** 与 **Ch.5（`TriTask 776.13 KB` 划痕 `28×28` 热图通过 `921600 bps` 回传 `_3d.json`）**，约 `45~55 s` 展示核心闭环。

#### Slide 15 · 系统演示(二)：`上位机全栈 3D 量测工作台与局域网看板`（`5:45 – 6:30`）
> **口播稿 + `:8090` 现场实操**：接着我们在本地浏览器打开 `http://127.0.0.1:8090/` 演示全栈 3D 工作台：
> - **现场实操步序**：
>   1. 在 **检测台（`LiveBenchView`）** 点击 **`标定模板`**（等效端侧 `KEY0`），拖入或切换 `-65/+65` 光偏样本验证面积稳定 `OK · PASS`；
>   2. 上传 **`mvtec_ng_scratch_01.png`**，打开 **「Web AI 实时推理」**（`onnxruntime-web` WASM），现场呈现 **`44.3 ms` 判出 `AI_NG · scratch (90.9%)`**，随即切换至 **`3D 地形` 视图**展示 `28×28 -> 64×48` 神经热图峰值 **`1.000`** 与 Y 向切片波形；
>   3. 切入 **`产线统计`（`AnalyticsView`）** 展示 **`Cp=1.03 / Cpk=0.83`** 与 **Nelson `R1超限`** 告警，并展示顶栏局域网扫码（`http://10.120.57.225:8090`）移动端联动。

#### Slide 16 · 系统演示(三)：`DNK230D 真机引脚映射、CMD:* 指令集与微调闭环`（`6:30 – 6:48`）
> **口播稿**：产线真机对接方面，左侧给出了 DNK230D 完整引脚映射：`GC2093` CSI-2、`ST7701` 屏、`KEY0/1/2`（`GPIO34/35/0`）、`GPIO42/43/44` PLC 脉冲及 `921600 bps` 串口。上位机可通过 `CMD:MODEL:*`、`CMD:FAST_ON`、`CMD:SD_SAVE_ON/OFF` 等指令远程热控；现场人员在画廊标定误检样本导出后，执行 `finetune_custom.py --compile-kmodel` 即可挂载 16 域基座增量重训并热切换上线。

#### Slide 17 · 开源交付：`GitHub 开源代码库、三大 XeLaTeX 交付物与快速复现`（`6:48 – 7:08`）
> **口播稿**：工程全部源码、16 域训练编译链、自动化测试脚本及三份 XeLaTeX 工程文档（使用手册、26/26 验收报告与本讲义）已全部托管于 GitHub 开源仓库 `mathMing/k230d-part-inspector`。本机仅需三条命令即可分别完成工作台启动、五层测试回归与产线微调重编。

#### Slide 18 · 总结与答辩致谢：`总结与答辩致谢 Q&A`（`7:08 – 7:30`）
> **口播稿**：最后总结，本系统在 128 MB 端侧极限资源下实现了“传统几何可解释 + KPU INT8 多模型 + 双模容灾留证 + Web WASM 3D”的工业全栈闭环。感谢各位老师聆听，请各位老师批评指正！

---

## 第二部分：评委高频硬核技术追问 Q&A（结合源码逐行拆解 · 10 大深水区问题）

### Q1：DNK230D 仅有 128 MB 物理内存且 CanMV 自由堆仅 ~3.90 MB，你们如何解决内存爆栈和 ROI 裁剪坐标偏移问题？

1. **一句话核心结论**  
   放弃对 `640×480 RGB565` 原图直接做 `copy(roi)`（规避约 `70 px` 硬件右偏与多路 VB 缓冲分配），改为全帧 `mean_pooled(2, 2)` 生成 `320×240` 灰度缓冲（约 `76 KB`），配合可选 `Sensor.CHN1 (224×224 RGBP888)` 零拷贝直通、`to_numpy_ref()` 原地视图与 `finally:` 块显式 `release()` + `nn.shrink_memory_pool()` + `gc.collect()`。

2. **底层工程原理深度展开**  
   - **坐标偏移根因**：在部分 CanMV K230D 固件中，对 `RGB565` 大图在非零 $x$ 偏移上调用 `raw_img.copy(roi=(rx, ry, rw, rh))` 时，底层 DMA 对齐导致画面发生约 `70 px` 横向偏移。`build_small_gray()` 先对整帧 `640×480` 调用 `raw_img.mean_pooled(2, 2)`，再调用 `to_grayscale(copy=True)` 并立即 `del small_rgb` + `gc.collect()`，在 `320×240` 上按 `roi_small = (rx//2, ry//2, rw//2, rh//2)` 切片运算，既消除硬件偏移又抑制传感器暗电流噪声。
   - **KPU 双路径零拷贝**：`enable_fast_channel()` 先检查 `gc.mem_free() >= 1200000` 门限，再配置 `CAM_CHN_ID_1` 直接由 ISP 输出 `224×224 Sensor.RGBP888`，推理时直接 `fast_img.to_numpy_ref().reshape((1, 3, self.in_h, self.in_w))` 零拷贝送入 `nn.from_numpy(arr)`；内存不足或单通道回退时走 `ai2d` 缩放或最近邻灰度降级，且每次切换模型或推理结束后严格释放全部输入/输出 `RuntimeTensor` 并收缩内存池。

3. **精确源码定位（`case2_part_inspector.py`）**  
   - 全帧 `2×2` 池化降采样：`case2_part_inspector.py` **L1022–L1033**（`build_small_gray`）  
   - `Sensor.CHN1` 硬件零拷贝配置与内存门槛：`case2_part_inspector.py` **L574–L589**（`enable_fast_channel`）  
   - `to_numpy_ref()` 零拷贝张量输入：`case2_part_inspector.py` **L670–L697**（`_set_input_from_sources`）  
   - 确定性张量释放与内存池收缩：`case2_part_inspector.py` **L532–L537**（`_load_model`）、**L974–L995**（`infer` `finally:` 与 `release`）

   ```python
   # case2_part_inspector.py L1022-1033 (去 docstring)
   def build_small_gray(raw_img, light_comp):
       small_rgb = raw_img.mean_pooled(CONFIG["pool_div"], CONFIG["pool_div"])
       small_gray = small_rgb.to_grayscale(copy=True)
       del small_rgb
       gc.collect()

       small_gray.gaussian(1)
       return small_gray

   # case2_part_inspector.py L670-676
   if self.fast_chn_active and self.sensor_ref is not None and self.in_c == 3:
       try:
           fast_img = self.sensor_ref.snapshot(chn=CAM_CHN_ID_1)
           arr = fast_img.to_numpy_ref().reshape((1, 3, self.in_h, self.in_w))
           in_tensor = nn.from_numpy(arr)
           self.kpu.set_input_tensor(0, in_tensor)
           return in_tensor, None
   ```

4. **实测验证数据**  
   - 端侧持续运行自由堆稳定在 **`MEM_FREE ≈ 3.90 MB`**，连续跑图零 `Out of fast frame buffer stack memory`；`TC-FW-01` 编译审计通过（`1,937` 行源码，0 语法/安全告警）。

---

### Q2：F2-2 自适应光照补偿如何在 `-75 ~ +75` 剧烈光偏下保持零件尺寸不漂移？端侧与 Web 端实现有何异同？

1. **一句话核心结论**  
   端侧不依赖容易放大学位反光的全局直方图拉伸，而是采用基于 ROI **背景主峰中位数 $M_{\text{bg}}$ 与暗部极值 $P_{\text{dark}}$** 的双峰动态阈值公式；Web 端则在此基础上先做 `min-max` 灰度归一化后再以 `mean - 24` 自适应分割，两端均实现强弱光下面积漂移近零。

2. **底层工程原理深度展开**  
   - **端侧实现（双峰抗反光阈值）**：当零件处于亮背景（绿色垫板/桌面）时，背景像素占 ROI 主导地位，因此 `stats.median()` 稳定锁定背景亮度 $M_{\text{bg}}$，而 `stats.min()` 锁定暗色零件主体极值 $P_{\text{dark}}$。端侧计算中点 `mid_v = (med_v + min_v) // 2`，并用 `hi = max(15, min(med_v - CONFIG["binary_offset"], mid_v + 12))`（其中 `binary_offset = 24`）生成二值窗口 `(0, hi)`，天然免疫局部高光点与全局照度偏移；亮零件暗背景时则对称取 `(lo, 255)`。
   - **Web 端实现（`visionEngine.js`）**：先遍历降采样后 ROI 灰度统计 `minG` 与 `maxG`（保底跨度 `span = Math.max(16, maxG - minG)`），将全图线性映射至 `[0, 255]` 写入 `norm` 缓冲并求均值 `normSum / nPix`，最终设定 `thresh = Math.max(40, Math.min(210, normSum / nPix - 24))`（未开启光照补偿时固定为 `128`）。

3. **精确源码定位**  
   - 端侧动态灰度阈值：`case2_part_inspector.py` **L1001–L1019**（`compute_dynamic_gray_threshold`）  
   - Web 端动态归一化与阈值：`web_showcase/frontend/src/utils/visionEngine.js` **L595–L626**（`evaluateFrame`）

   ```python
   # case2_part_inspector.py L1015-1019
   else:
       # 背景较亮/绿色垫板，零件较暗：取背景中位数与暗部最小值的中间点，不受局部反光高点干扰
       mid_v = (med_v + min_v) // 2
       hi = max(15, min(med_v - CONFIG["binary_offset"], mid_v + 12))
       return [(0, hi)]
   ```

   ```js
   // web_showcase/frontend/src/utils/visionEngine.js L611-622
   if (useLightComp) {
     const span = Math.max(16, maxG - minG);
     const invSpan255 = 255.0 / span;
     let normSum = 0;
     for (let i = 0; i < nPix; i++) {
       let v = ((gray[i] - minG) * invSpan255 + 0.5) | 0;
       if (v < 0) v = 0; else if (v > 255) v = 255;
       norm[i] = v;
       normSum += v;
     }
     thresh = Math.max(40, Math.min(210, normSum / nPix - 24));
   }
   ```

4. **实测验证数据**  
   - 浏览器实测 `browser_eval_results.json`（`uploaded_batch_8`）：以 `01_ok_normal.png`（面积 `119,676 px`）标定后，弱光 `04_ok_dim_25.png` 面积仍为 **`119,676 px`（漂移 0.00%）**，强光 `08_ok_bright_25.png` 面积为 **`119,636 px`（漂移 0.033% < 0.04%）**；`-65/+65` 全光偏仿真与 8 张批测均 **0 误报**。

---

### Q3：位姿无关主轴配准如何实现？当零件存在不对称缺角导致质心/主轴发生偏转时，如何防止配准“反向掩盖”缺陷？

1. **一句话核心结论**  
   通过一阶矩质心对齐与二阶矩主轴角 $\theta$（Web 端并测试 $\theta$ 与 $\theta + \pi$ 消除 $180^\circ$ 对称二义性）对齐零件，并引入 **`0.85×` 最小差分门控**：只有对齐后差分显著低于未对齐基准的 `85%` 时才采纳旋转对齐，再通过 `map_rect_from_centered()` 将缺陷框逆映射回原图坐标系。

2. **底层工程原理深度展开**  
   - **正问题（主轴偏移陷阱）**：若矩形或金属片一角缺失，前景二阶中心矩的主轴角度会发生约 $10^\circ\sim14^\circ$ 偏转。如果无条件按新主轴强行旋转再与模板做差分，旋转插值反而会“挪动”剩余轮廓去迎合模板，使真正缺角区域的差分面积被稀释甚至抵消。
   - **端侧 `0.85×` 门控与逆映射**：`analyze_small_roi()` 先在不旋转、仅按模板质心 `(tpl_cx_s, tpl_cy_s)` 居中的图 `raw_img_d` 上计算差分均值 `raw_score`；再按检测到的质心 `(cx_s, cy_s)` 与候选角 `rot_cand = -dtheta` 计算 `aligned_score`。仅当 `aligned_score < raw_score * 0.85` 时才采纳 `aligned_img_d`，否则回退 `raw_img_d` 并清零 `rot_used = 0.0`、`pose_dx = pose_dy = pose_deg = 0`，直接暴露缺角红框！采纳对齐后，`map_rect_from_centered()` 按 `-rot_deg` 旋转矩阵变换缺陷框四角并重算轴对齐包围盒返回原图。
   - **Web 端实现**：先在 `1/4` 降采样粗网格 `coarseCur/coarseTpl` 上分别检验纯平移（`shiftDiff < bestCoarseDiff * 0.85`）以及 `dRad` / `dRad + Math.PI` 两个方向的 `rDiff < bestCoarseDiff * 0.85`，通过门控才在全 `sw×sh` 网格执行精确旋转并由 `mapPointFromTpl()` 逆映射缺陷框。

3. **精确源码定位**  
   - 端侧 `0.85×` 最小差分门控：`case2_part_inspector.py` **L1283–L1357**（`analyze_small_roi`）  
   - 端侧中心坐标逆映射函数：`case2_part_inspector.py` **L1058–L1079**（`map_rect_from_centered`）  
   - Web 端平移 + `0 / π` 旋转双候选与 `0.85×` 门控：`web_showcase/frontend/src/utils/visionEngine.js` **L734–L759**、`L848–L860`

   ```python
   # case2_part_inspector.py L1301-1318
   aligned_img_d = make_centered_gray(small_gray, cx_s, cy_s, bg_med, rot_deg=rot_cand)
   aligned_img_d.difference(tpl_small)
   aligned_img_d.binary([(CONFIG["diff_thresh"], 255)])
   aligned_img_d.erode(1)
   aligned_score = aligned_img_d.get_statistics(roi=diff_roi).mean()
   if aligned_score < raw_score * 0.85:
       del raw_img_d
       diff_img = aligned_img_d
       ref_cx_s, ref_cy_s = cx_s, cy_s
       rot_used = rot_cand
   else:
       del aligned_img_d
       diff_img = raw_img_d
       ref_cx_s, ref_cy_s = tpl_cx_s, tpl_cy_s
       rot_used = 0.0
   ```

4. **实测验证数据**  
   - `evalRes` 20 样本与外部 8 PNG 均精准通过：旋转偏移件 `shifted_ok`（`+38, -26, +14°`）稳定判 `OK · PASS`；缺角件 `16_ng_missing_corner_0.png` 精准触发 `DEFECT_LOC` 红框定位（`TP=4, FP=0, FN=0`）。

---

### Q4：规定任务 4 直线棱边与 v6.0 物理边缘直线度 `compute_edge_straightness()` 如何设计？为什么平直双倒角零件不会误报？

1. **一句话核心结论**  
   规定 4 采用 `find_line_segments` + `3 px` 容带迭代共线合并消除旋转锯齿判 `EDGE_NG`；v6.0 新增 `compute_edge_straightness()` 融合 `find_lines` 霍夫参考主轴与 `find_line_segments` 局部线段正交残差判 `STRAIGHT_NG`，并通过 **`(round(d_mid, 2), -llen)` 排序 + `_no_heavy_overlap()` 切向重叠排斥（`> 0.35` 过滤）** 屏蔽紧邻主直边的短斜倒角线段。

2. **底层工程原理深度展开**  
   - **为什么双倒角良品容易误报**：工程零件直边两端常带有短斜倒角或轻微导圆，若直接把满足角度差 $\le 14^\circ$ 且中心距 $d_{\text{mid}} \le 12\,\text{px}$ 的所有小线段无条件纳入正交偏差统计，靠近主边或略带斜度的倒角端点会拉大 `max(dists) - min(dists)`，造成良品直边误报。
   - **源码中的两重抗误报机制**：
     1. **主轴与共线聚簇**：优先使用 `small_gray.find_lines(roi=roi_small, threshold=1100, theta_margin=25, rho_margin=25)` 生成物理参考轴；若未检出霍夫线，则按长度降序选取最长线段作为主轴；
     2. **距离优先 + 切向重叠互斥**：对候选段构造元组 `(d_mid, -s[11], s)` 并按 `key=lambda item: (round(item[0], 2), item[1])` 排序（先选贴近参考轴且最长的真实主体段），在入簇前调用 `_no_heavy_overlap(s, cluster, x0, y0, tx0, ty0)` 检查切向投影区间重叠率 `ov > 0.35 * min(la, lb)`——一旦与主体直边切向重叠超过 `35%` 即判定为双线重影或倒角伴生杂段并剔除；最终只对干净的共线接续簇计算端点正交跨度 `span` 与最大绝对偏离 `abs_dev`，并在 `evaluate_quality()` 中减去模板基准直线度后与 `tol_straightness_px`（默认 `8.0 px`）比较判 `STRAIGHT_NG`。

3. **精确源码定位**  
   - 端侧 `compute_edge_straightness()` 与 `_no_heavy_overlap()`：`case2_part_inspector.py` **L1087–L1196**（其中 `_no_heavy_overlap` **L1139–L1147**，排序与聚类 **L1172–L1194**）  
   - 直线度超限判定：`case2_part_inspector.py` **L1412–L1415**  
   - Web 端 `extractStraightSegments()`（`MAX_GAP = 3 / scaleDiv` 共线合并）与 `computeMaskStraightnessPx()`：`web_showcase/frontend/src/utils/visionEngine.js` **L32–L173**、**L473–L525**

   ```python
   # case2_part_inspector.py L1177-1182
   cands.append((d_mid, -s[11], s))
   cands.sort(key=lambda item: (round(item[0], 2), item[1]))
   cluster = []
   for _, _, s in cands:
       if _no_heavy_overlap(s, cluster, x0, y0, tx0, ty0):
           cluster.append(s)
   ```

4. **实测验证数据**  
   - `TC-FW-05` 实测（`local_test_results.json`）：平直双倒角零件残差 **`0.0 px -> PASS`**；折弯/啃边零件残差 **`11.0 px -> STRAIGHT_NG`**（耗时 `0.13 ms`）。浏览器端 4 张实物 OK 样本直线度实测为 `0.0 ~ 2.0 px`。

---

### Q5：如何彻底解决板端写 SD 卡报 `EIO` 导致的花屏熄屏问题？`HybridSafeArchive` 双模容灾如何保证断网不停机、重连不丢数？

1. **一句话核心结论**  
   `EIO` 源于早期版本联机时高频向老化/慢速 FAT32 SD 卡写图引起驱动阻塞与帧栈耗尽；v6.0 `HybridSafeArchive` 在**联机态零落盘**，仅通过 `921600 bps` 串口单行文本协议与 `ulab.numpy` 矢量化压缩的 `784 B` 热图实时传回 PC，仅在**脱机断网**（或强制 `CMD:SD_SAVE_ON`）时启用 `/data|/sdcard/qc_archive` 20 张环形淘汰、`statvfs` 水位线、`seq_counter.txt` 断电续号与 `EIO` 永久熔断。

2. **底层工程原理深度展开**  
   - **联机零写盘路径（`PC_STREAM`）**：当上位机建链下发任意 `CMD:` 后，`notify_host_cmd()` 置 `self.host_connected = True`。抓拍时先 `img_to_send.mean_pooled(2, 2)` 再压缩 JPEG（`~6 KB`），同时 `KPUHybridClassifier._encode_heatmap_b64()` 优先利用板端 C 级 `ulab.numpy` 将 `28×28` 概率图向量化量化为 `uint8`（`784 B` → `1,048` 字符 Base64），打包成 `__PC_ARCHIVE__:<json>__IMG_B64__:<b64>__END__` 单行帧直出串口。PC 端 `server.py` 的 `_handle_archive_line()` 解析后写入本地硬盘并生成 `<part_code>_3d.json` 侧车热图。
   - **脱机安全环形 + `EIO` 熔断（`SD_RING`）**：未收到宿主机指令时自动探测 `/data/qc_archive` → `/sdcard/qc_archive`，启动时读取 `seq_counter.txt` 将 `self.seq_id = last_val + 1` 确保断电续号；写图前调用 `os.statvfs()` 核验空闲空间 $\ge 2\,\text{MB}$ 并用 `_evict_oldest_if_needed(20)` 保持最多 20 张 JPG 滚动淘汰；一旦底层抛 `OSError/EIO`，`except` 分支立即置 `self.disk_circuit_broken = True`，永久熔断后续写盘并切换状态标 `SD_ERR`，保证视觉检测与 LCD 画面零崩溃。

3. **精确源码定位**  
   - `HybridSafeArchive` 完整类（探测、续号、`statvfs`、20 张环形、EIO 熔断、`__PC_ARCHIVE__`）：`case2_part_inspector.py` **L112–L320**  
   - `ulab.numpy` 矢量化热图 Base64 编码：`case2_part_inspector.py` **L776–L801**（`_encode_heatmap_b64`）  
   - 上位机单行协议解析与 `_3d.json` 落盘：`web_showcase/server.py` **L763–L818**（`_handle_archive_line`）

   ```python
   # case2_part_inspector.py L243-250
           with open(self.archive_dir + "/qc_log.csv", "a") as cf:
               cf.write(csv_line)
           with open(self.archive_dir + "/seq_counter.txt", "w") as sf:
               sf.write(str(sid))
           return True
       except Exception:
           self.disk_circuit_broken = True
           return False
   ```

4. **实测验证数据**  
   - `TC-FW-02 / 03 / 04`（`local_test_results.json`）：`28×28` 编为 `784 B`（`1,048` 字符 Base64），串口帧 `2,371 B` 无损解码落盘 `/qc_images/P00007_3d.json`；脱机 25 连拍环形锁定 20 张（`P00006..P00025`），重启续号 `27`，注入 `EIO` 异常后瞬时熔断无崩溃。

---

### Q6：`MobileNetV2TriTask` 为什么能从 Exp1/Exp2 的 83.3%/72.2% 跃升至 INT8 100.0%？`nncase 2.9.0` 编译中踩过哪些硬坑？

1. **一句话核心结论**  
   `Exp1 TinyPartNet`（`83.3%`, `good 14.3%`）与 `Exp2 MBV2-T14`（`72.2%`, 划痕 `0.0%`）失败在于 `128×128` 灰度输入抹平了 `1~2 px` 金属细划痕；`Exp4 TriTask` 升级为 `224×224` RGB 浅深双尺度特征拼接、全静态 KPU 友好算子，并由 `ResNet50TriTaskTeacher` 做温度 $T=3$ 软标签 + 热图 $L_2$ 蒸馏，编译时通过禁用动态插值、`np.ascontiguousarray` 与每进程 `/tmp` 隔离根除 `nncase 2.9.0` 报错。

2. **底层工程原理深度展开**  
   - **架构与异构蒸馏**：`MobileNetV2TriTask` 抽取 `features[:7]`（`32×28×28` 保留高分辨率微划痕）与 `features[7:14]`（`96×14×14` 语义），用分解静态池化 `avg_pool2d(4,4)->7×7` 与 `2×2->7×7` 替代 `AdaptiveAvgPool2d`（避免 `nncase` 图切分退化），并用固定 `nn.Upsample(scale_factor=2, mode="nearest")` + `3×3` 卷积输出 `28×28` 异常热图（全参数 `556,336`）。训练时先在 Colab L4 训练 `ResNet50TriTaskTeacher`（`100.0%` / `Pix-AUROC 0.9970`），再用 `loss = loss_hard + 0.5*(loss_kd_cls + 0.5*loss_kd_sub) + 0.4*loss_kd_map`（温度 `T=3.0`）蒸馏学生网 60 轮。
   - **`nncase 2.9.0` 编译三大坑及解法**：
     1. **非连续内存张量步长错位**：`arr.transpose(2, 0, 1)[None]` 是非 C 连续视图，直接喂 `nncase.RuntimeTensor.from_numpy` 会按 HWC 步长错读导致精度雪崩 → 强制包一层 `np.ascontiguousarray(...)`；
     2. **多进程 `gmodel_dump_dir` 竞态崩溃**：`nncase.Simulator` 在 cwd 下读写 `gmodel_dump_dir/<id>/`，8 进程并发必冲突 → `_sim_worker_init()` 内为每个 worker 创建独立 `/tmp/nncase_sim_<pid>_` 并 `os.chdir(td)`；
     3. **动态算子与环境变量**：严格导出静态 `opset 13` ONNX，并在 WSL2 中注入 `DOTNET_ROOT` 与 `NNCASE_PLUGIN_PATH`。

3. **精确源码定位**  
   - `TinyPartNet` / `MobileNetV2Trunc14` 基线：`k230d_ai/train_part_cls.py` **L49–L118**  
   - `MobileNetV2TriTask` 静态分解池化与三输出：`k230d_ai/train_advanced_suite.py` **L136–L195**  
   - `ResNet50TriTaskTeacher` 异构蒸馏损失：`k230d_ai/train_advanced_suite.py` **L198–L244**、**L722–L750**  
   - `np.ascontiguousarray` 与 `/tmp` 隔离：`k230d_ai/compile_v4_kmodels.py` **L61–L65**、**L117–L126**

   ```python
   # k230d_ai/train_advanced_suite.py L183-187
   e_avg = F.avg_pool2d(F.avg_pool2d(f7, 4, 4), 7, 7)
   e_max = F.max_pool2d(F.max_pool2d(f7, 4, 4), 7, 7)
   l_avg = F.avg_pool2d(F.avg_pool2d(f14, 2, 2), 7, 7)
   l_max = F.max_pool2d(F.max_pool2d(f14, 2, 2), 7, 7)

   # k230d_ai/compile_v4_kmodels.py L61-65
   def load_png_nchw_u8(img_path: Path) -> np.ndarray:
       with Image.open(img_path) as im:
           arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
       return np.ascontiguousarray(arr.transpose(2, 0, 1)[None])
   ```

4. **实测验证数据**  
   - `eval_report.json` & `wsl_kmodel_results.json`：`part_cls_tritask.kmodel` 仅 **`776.13 KB`**，在 `nncase 2.9.0 Simulator` 留出验证集 (`n=36`) 达二分类 **`100.0%`**、5 细类 **`100.0%`**、划痕 **`100.0%`**、Pixel-AUROC **`0.9988`**、`NG Mask IoU` **`0.7388`**、均值余弦 **`0.9992`**（16 实物对拍 `TC-KPU-02` `100.0%`，OK 热峰 `0.3579` vs NG `1.0000`）。

---

### Q7：16 域训练如何解决样本域差与手性破坏？v6.0 `Uni16` 在零重训下是如何做到 `92.49% -> 96.05%` 的？

1. **一句话核心结论**  
   训练端通过 `apply_gc2093_degradation()` 模拟产线炫光、并在 `gpu_batch_augment()` 中执行纯旋转仿射、**严禁镜像翻转**以保护零件手性；推理端由 `calibrate_uni16_thresholds.py` 搜索各工业域最优融合系数 $\alpha_d$ 与阈值 $\tau_d$（融合分类头与 `28×28` 热图峰值）并固化进固件查表，零重训将 16 域 INT8 准确率从 `92.49%` 提升至 `96.05%`。

2. **底层工程原理深度展开**  
   - **16 域物理退化与手性保护**：`gpu_batch_augment()` 生成 $0\sim 2\pi$ 纯旋转矩阵 `[cos_t, sin_t, tx; -sin_t, cos_t, ty]`，经 `F.affine_grid` + `grid_sample` 同步变换图像和 `224×224` 掩码，从数学上保证行列式恒为正（严格禁用水平/垂直镜像，防止 `metal_nut` 的 `flip` 缺陷或非对称螺纹被翻转为正常拓扑）。随后 `apply_gc2093_degradation()` 以 `25%` 概率注入 $\gamma \sim U(0.86, 1.15)$ 的非线性炫光抖动，弥合 MVTec/Kolektor 高清图与低成本 MIPI 镜头工况的域差。
   - **v6.0 零重训分域融合校准**：INT8 量化后，某些局部小缺陷（如 `capsule` 微裂、`metal_nut` 细划痕）在全局分类概率 $p_{\text{ng}}$ 上偏保守，但在空间分支 $28\times28$ 热图峰值 $\max(\hat{M})$ 上响应强烈。`calibrate_uni16_thresholds.py` 对 759 帧 INT8 仿真输出在 $\alpha \in \{1.0, 0.90, 0.80, 0.65, 0.50, 0.35\}$ 与 $\tau \in [0.15, 0.85]$ 上按域网格搜索 `score = alpha * p_ng + (1 - alpha) * max_map_v`（且只有严格优于原生 `@0.50` 时才覆盖默认 `(1.0, 0.50)` 防过拟合），并用分层 5 折交叉验证 OOF 检验泛化性，最终将 `UNI16_DOMAIN_ALPHA / THRESH` 烧入端侧固件。

3. **精确源码定位**  
   - 纯旋转手性保护：`k230d_ai/train_advanced_suite.py` **L395–L423**（`gpu_batch_augment`）  
   - GC2093 退化模拟：`k230d_ai/train_v4_industrial.py` **L188–L195**（`apply_gc2093_degradation`）  
   - 分域网格搜索与 5 折 OOF 校准：`k230d_ai/calibrate_uni16_thresholds.py` **L56–L117**（`fit_domain_param`, `stratified_5fold_cv`）  
   - 固件查表与在线融合推断：`case2_part_inspector.py` **L493–L494**、**L953–L960**

   ```python
   # k230d_ai/calibrate_uni16_thresholds.py L58-66
   alphas = [1.0, 0.90, 0.80, 0.65, 0.50, 0.35]
   taus = np.round(np.arange(0.15, 0.855, 0.01), 2)
   best_key = (-1.0, -1.0, -1.0)
   best_alpha = 1.0
   best_tau = 0.50
   for alpha in alphas:
       scores = alpha * p_ngs + (1.0 - alpha) * max_maps
       for tau in taus:
           acc, bal, _ = _score_acc(ys, scores, float(tau))
   ```

4. **实测验证数据**  
   - `uni16_calibration.json` & `eval_report.json`：`part_uni16.kmodel`（`779.12 KB`）域识别 **`100.0%`**，759 帧全 16 域二分类从原生 `92.49% (702/759)` 升至 **`96.05% (729/759)`**（`TP=388, TN=341, FP=14, FN=16`），5 折 OOF 为 **`93.68%`**；`capsule` `67.5% -> 82.5% (+15.0%)`、`screw` `79.17% -> 89.58% (+10.42%)`，8 个域达到 `100.0%`。

---

### Q8：面对产线全新的未见过零件，如何不写代码冷启动？如何通过画廊复核完成闭环微调并免重启上线？

1. **一句话核心结论**  
   面对全新无缺陷样本，切换至 `PatchCore v4` 模式后按 `KEY0`（或 `CMD:PCORE_REG`）采集良品特征在板端构建 `<= 240` 条（`< 31 KB` RAM）原型库即可零训练检出异常；随着产线积累真实误检图像，在画廊复核导出 `custom_board` 并执行 `finetune_custom.py --compile-kmodel`（加载 16 域基座 `industrial_backbone.pt` 且冻结 `early`）生成 `part_cls_custom.kmodel`，发 `CMD:MODEL:custom` 免重启热切换上线。

2. **底层工程原理深度展开**  
   - **PatchCore v4 冷启动与 `screw` 旋转消融**：`patchcore_feat.kmodel`（`761.83 KB`）以 `industrial_backbone.pt` 初始化并仅微调 `late[3:]+proj`（`[1, 32, 14, 14]`）。板端 `register_pcore_sample()` 对每帧取步长下采样 `~48` 个归一化向量入库（上限 `240` 条），推理时用 `np.dot(vecs, self.pcore_bank.transpose())` 算余弦距离并取 `top-5` 均值与 `pcore_thresh = 0.28` 比较。此外我们在 `train_v4_industrial.py` 对 `screw` 做主轴旋转对齐消融发现：FP32 下旋转对齐将 Image-AUROC 从 `0.5733` 拉升至 `0.7741 (+0.2008)`，但 INT8 下 `screw_aligned` 降至 `0.6200`（双线性旋转插值对高频螺纹的模糊被 INT8 量化放大），因此产线高精度小螺纹件建议结合几何尺寸辅助判废。
   - **画廊闭环微调**：操作员在网页画廊标定 `OK / NG / EXCLUDE` 后，`POST /api/export-dataset` 调用 `export_custom_dataset()` 自动跳过 `.svg` 示范帧并将真实图片导出至 `datasets/custom_board/{good,ng}/`；`finetune_custom.py` 加载 `industrial_backbone.pt` 的 `early/late/up_proj/seg_head` 并冻结 `model.early.parameters()` 仅微调高层与头网络，导出静态 `part_cls_custom.onnx` 并可调用 WSL2 重编 `.kmodel`。

3. **精确源码定位**  
   - `PatchCore` 板端原型建库与 `top-5` 距离推理：`case2_part_inspector.py` **L810–L899**（`register_pcore_sample`, `infer`）  
   - `PatchCore v4` 对比微调与 `screw` 旋转消融：`k230d_ai/train_v4_industrial.py` **L422–L516**  
   - 宿主机过滤 `.svg` 导出真实微调集：`web_showcase/server.py` **L410–L464**（`export_custom_dataset`）  
   - 加载 `industrial_backbone.pt` 与冻结 `early` 微调：`k230d_ai/finetune_custom.py` **L183–L208**

   ```python
   # k230d_ai/finetune_custom.py L183-194
   if args.backbone.exists():
       bb = torch.load(args.backbone, map_location="cpu", weights_only=False)
       model.early.load_state_dict(bb["early"])
       model.late.load_state_dict(bb["late"])
       model.up_proj.load_state_dict(bb["up_proj"])
       model.seg_head.load_state_dict(bb["seg_head"])
       backbone_used = str(args.backbone.name)
       print(f"[工业基座初始化] 已加载 16 域预训练权重: {args.backbone}", flush=True)

   # 冻结底层 early，放开 late + up_proj + 分类/热图头适配当前相机与打光工况
   for p in model.early.parameters():
       p.requires_grad_(False)
   ```

4. **实测验证数据**  
   - `PatchCore v4 INT8`（`TC-KPU-05`）：特征余弦 **`0.9945`**（16 样对拍 `0.9975`），`bottle` **`1.0000`**、`metal_nut` **`0.9980`**、`kolektor_sdd2` **`0.9359`**（Pix **`0.9957`**），OK vs NG 分离裕度 **`+1.5316`**；`TC-AI-FT01` 实测 2 轮微调导出 `2,169.62 KB` ONNX，验证集准确率 `100.0%`。

---

### Q9：上位机如何在无第三方 WS 库下实现 0.25 ms WebSocket 推送、浏览器真实 AI 推理驱动 3D 地形以及 3× 几何提速？

1. **一句话核心结论**  
   `server.py` 基于 Python 标准库原生实现 RFC 6455 帧编解码（实测 Ping-Pong **`0.25 ms`**）；浏览器通过 `onnxruntime-web/wasm` 单线程 SIMD 加载 `part_cls_tritask.onnx` 无边框直传推算 `prob28` 并插值驱动 Three.js `Surface3DViewer`；`visionEngine.js` 对齐端侧 **`DIV=2 (420×324)`** 网格、缓存背景离屏 Canvas 并去 `shadowBlur`，实现评测 **`2.83× ~ 3.15×`** 提速且保持 **`100.0%`**。

2. **底层工程原理深度展开**  
   - **零依赖 RFC 6455 WebSocket**：`_handle_websocket()` 解析 `Sec-WebSocket-Key` 后与魔数拼接算 SHA-1 + Base64 返回 `101 Switching Protocols`，支持 `126/127` 扩展帧长解码、`mask_key` 异或去掩码、Opcode `0x9/0xA` 心跳及多线程安全广播。
   - **Web ONNX WASM 与无边框防误报修复**：`webAiEngine.js` 强设 `numThreads = 1` 与 `simd = true` 并托管本地 `/ort/` 路径，规避静态 HTTP 服务无 `COOP/COEP` 响应头导致的 `SharedArrayBuffer` 报错；`LiveBenchView.vue` 的 `getAiCropSpec()` 在有上传图像时直接把**无边框原图 `uploadedImage`** 送入 `runWebTriTaskInference(..., 0.65, 0.45)`（修复早期从带边框 Canvas 裁剪导致 `mvtec_ok_01` 得分 `0.59 > 0.55` 误报的故障），再用 `mergeHeatmapIntoViz3d()` 将 `28×28` 概率图双线性插值至 `64×48` 驱动 Three.js 高度场；`AnalyticsView.vue` 同步计算 $C_p / C_{pk}$ 与 Nelson R1/R2/R3 告警。
   - **`DIV=2` 几何 3× 加速**：`visionEngine.js` 对齐端侧逻辑设 `DIV = (rw >= 120 && rh >= 120) ? 2 : 1`（`840×648 -> 420×324`），复用模块级 TypedArray 缓冲池 `_roiPools`，把背景网格缓存到 `_gridOverlayCanvas`，去掉昂贵的 CPU `shadowBlur` 并以 `fastEval: !outCtx` 跳过无头批测下的额外视觉渲染。

3. **精确源码定位**  
   - 标准库 RFC 6455 WS Hub 与握手解码：`web_showcase/server.py` **L52–L99**、**L941–L1007**  
   - `onnxruntime-web/wasm` 推理与 `64×48` 3D 插值：`web_showcase/frontend/src/utils/webAiEngine.js` **L29–L56**、**L117–L260**  
   - 无边框原图输入与 `ngThresh=0.65`：`web_showcase/frontend/src/views/LiveBenchView.vue` **L533–L582**  
   - `DIV=2` 缓冲池与离屏网格缓存：`web_showcase/frontend/src/utils/visionEngine.js` **L9–L30**、**L197–L226**、**L579–L626**  
   - `Surface3DViewer` 渲染与 `AnalyticsView` SPC/Nelson：`Surface3DViewer.vue` **L259–L335**、`AnalyticsView.vue` **L172–L244**

   ```js
   // web_showcase/frontend/src/utils/visionEngine.js L582-586
   const rw = roi.w;
   const rh = roi.h;
   const DIV = (rw >= 120 && rh >= 120) ? 2 : 1;
   const sw = Math.floor(rw / DIV);
   const sh = Math.floor(rh / DIV);
   ```

4. **实测验证数据**  
   - `local_test_results.json` & `browser_eval_results.json`：WS Ping-Pong **`0.25 ms`**；Chromium 上传 `mvtec_ng_scratch_01.png` 实时推理 **`44.3 ms`** 判 `AI_NG · scratch (90.9%)` 并驱动 3D 地形峰值 **`1.000`**；`EvalView` 20 样本从 `176.3 -> 62.2 ms (2.83×)`、8 PNG 从 `162.0 -> 51.5 ms (3.15×`，纯 JS `40.6 ms`)，双基准 **`100.0%`**。

---

### Q10：产线 PLC 踢料脉冲如何避免阻塞视觉主循环？未物理接入 `COM9` 开发板时，你们如何证明工程交付的真实可信度？

1. **一句话核心结论**  
   `PLCTrigger` 采用基于 `time.ticks_ms()` 与 `time.ticks_diff()` 的非阻塞状态机，触发 `GPIO42/43` 后立即返回并在主循环末尾 `update()` 到期清零（固定 `80 ms` 脉冲，零 `sleep` 阻塞）；对于未物理接入 `COM9` 的客观边界，我们通过**五层自动化与指令级仿真闭环（`26/26 PASS`）**完成等价验证并公开披露边界。

2. **底层工程原理深度展开**  
   - **非阻塞 PLC 状态机**：工业产线绝不允许使用 `time.sleep_ms(80)` 死等脉冲复位，否则会直接丢帧并拖垮 `6~7 FPS` 主循环。`PLCTrigger.trigger(is_ok)` 只做两件事：拉高对应光耦引脚（`IO42` NG 或 `IO43` OK），并通过 `self.off_ms = time.ticks_add(time.ticks_ms(), 80)` 设定截止时间戳；主循环每轮调用 `plc.update()`，用 `time.ticks_diff(time.ticks_ms(), self.off_ms) >= 0` 判断（防 32 位毫秒计数器溢出）并在到期时置零引脚。引脚不可用时 `__init__` 捕获异常置 `self.ready = False` 静默降级。
   - **未接 `COM9` 时的等价闭环验证法**：
     1. **Layer 1 端侧单测（5/5）**：在隔离命名空间用 `DummyPin/FPIOA` 与 `ulab` 替身执行固件编译、`HybridSafeArchive` 20 张环形/EIO 熔断、`compute_edge_straightness()`、串口帧解码及 `PLCTrigger` `80 ms` 非阻塞清零实测；
     2. **Layer 2–3 宿主机服务与微调（10/10）**：验证真实串口枚举拦截与 `COM99` 容错、WS/ONNX/QR 与 `finetune_custom.py` 增量微调；
     3. **Layer 4 WSL2 `nncase 2.9.0 Simulator`（5/5）**：在指令级仿真器跑通全部 5 份 `.kmodel` 与 759 帧 `Uni16` 校准；
     4. **Layer 5 真实 Chromium E2E（6/6）**：零 mock 实测浏览器 Web ONNX WASM、Three.js 3D、SPC 与 `DIV=2` 双基准。

3. **精确源码定位**  
   - `PLCTrigger` 非阻塞状态机：`case2_part_inspector.py` **L401–L474**  
   - 宿主机未连板串口安全拦截（`/api/ports`, `/api/remote-cmd`）：`web_showcase/server.py` **L1024–L1034**、**L1135–L1137**

   ```python
   # case2_part_inspector.py L426-434 & L447-456
   def trigger(self, is_ok):
       if not (self.ready and self.enabled):
           return
       try:
           self.ok_pin.value(1 if is_ok else 0)
           self.ng_pin.value(0 if is_ok else 1)
           self.off_ms = time.ticks_add(time.ticks_ms(), CONFIG["plc_pulse_ms"])
       except Exception:
           pass

   def update(self):
       if not self.ready or self.off_ms == 0:
           return
       if time.ticks_diff(time.ticks_ms(), self.off_ms) >= 0:
           try:
               self.ng_pin.value(0)
               self.ok_pin.value(0)
           except Exception:
               pass
           self.off_ms = 0
   ```

4. **实测验证数据**  
   - `local_test_results.json`：`TC-FW-02` 验证 `GPIO42` `80 ms` 脉冲非阻塞自动复位；`TC-API-07` 实测枚举 `COM3~COM8`（6 个虚拟蓝牙串口），离线指令与无效 `COM99` 均安全返回 `ok=False`；全栈五层 **`26/26 PASS`**，边界诚实写入 [`k230d_test_report.pdf`](../test_report/k230d_test_report.pdf) 与讲义 Slide 13。

---

## 第三部分：1 分钟极速救场速查卡（核心参数与源码位置一表通）

| 核查维度 | 核心实测指标 / 关键常数 | 第一手源码 / 报告精准定位 |
| :--- | :--- | :--- |
| **硬件外设映射** | `GC2093` CSI2 · `ST7701` `640×480` · `KEY0/1/2`=`IO34/35/0` · `LED`=`IO61/59` · `BEEP`=`IO60(PWM0)` · `PLC`=`IO42/43/44` (`80ms`) | [`case2_part_inspector.py`](../../case2_part_inspector.py) L102–L105, L352–L422 |
| **内存与降采样** | 自由堆 `MEM_FREE ≈ 3.90 MB`；`mean_pooled(2,2)` -> `320×240` (`76 KB`)；`CHN1` 门限 `mem_free >= 1.2 MB` | [`case2_part_inspector.py`](../../case2_part_inspector.py) L579–L585, L672, L1022–L1033 |
| **几何判废公差** | `area 12%` · `perim 15%` · `circ 0.18` · `aspect 0.20` · `seg_cnt ±3` · `straightness <= 8.0 px` · 门控 `0.85×` | [`case2_part_inspector.py`](../../case2_part_inspector.py) L67–L73, L1087–L1196, L1306, L1404–L1416 |
| **双模容灾留证** | 联机 `921600 bps` `__PC_ARCHIVE__` + `784 B` 热图；脱机 `/data\|/sdcard/qc_archive` 20 张环形 + `statvfs >= 2MB` + `EIO` 熔断 | [`case2_part_inspector.py`](../../case2_part_inspector.py) L112–L320, L776–L801 |
| **16 域数据集** | MVTec 15 类 + `KolektorSDD2`：**`8,689` 原图 + `1,614` 掩码 + `366` 合成**；禁镜像护手性 + `25%` GC2093 炫光 | [`train_advanced_suite.py`](../../k230d_ai/train_advanced_suite.py) L395–L423；[`train_v4_industrial.py`](../../k230d_ai/train_v4_industrial.py) L188–L195 |
| **TriTask INT8** | `part_cls_tritask.kmodel` (**`776.13 KB`**, `556,336` 参数)：二分类/5细类 **`100.0%`**，Pix-AUC **`0.9988`**，IoU **`0.7388`**，cos **`0.9992`** | [`eval_report.json`](../../k230d_ai/out/eval_report.json) L1–L170；[`train_advanced_suite.py`](../../k230d_ai/train_advanced_suite.py) L136–L195 |
| **Uni16 16 域校准** | `part_uni16.kmodel` (**`779.12 KB`**, `559,163` 参数)：759 帧原生 `92.49%` → **校准 `96.05%` (`729/759`)**，OOF **`93.68%`**，域识别 **`100.0%`** | [`uni16_calibration.json`](../../k230d_ai/out/uni16_calibration.json)；[`calibrate_uni16_thresholds.py`](../../k230d_ai/calibrate_uni16_thresholds.py) L56–L117 |
| **PatchCore & 微调** | `patchcore_feat.kmodel` (**`761.83 KB`**, `16 KB` 库)：`bottle 1.0000` · `metal_nut 0.9980` · `kol_sdd2 0.9359` · 分离裕度 **`+1.5316`** | [`eval_report.json`](../../k230d_ai/out/eval_report.json) L405–L545；[`finetune_custom.py`](../../k230d_ai/finetune_custom.py) L183–L208 |
| **Web 全栈与加速** | WS Ping-Pong **`0.25 ms`**；Web WASM **`44.3 ms`** (`90.9%` / 3D 峰 `1.000`)；`DIV=2` 20 样 **`62.2 ms`** / 8 PNG **`51.5 ms`** (`100%`) | [`server.py`](../../web_showcase/server.py) L941–L1007；[`webAiEngine.js`](../../web_showcase/frontend/src/utils/webAiEngine.js)；[`visionEngine.js`](../../web_showcase/frontend/src/utils/visionEngine.js) L584–L626 |
| **全栈测试与边界** | 五层 **`26/26 PASS`**（`L1=5, L2=9, L3=1, L4=5, L5=6`）；未接物理 `COM9`（`COM3~COM8` 蓝牙串口），Mock+Simulator 等效闭环 | [`local_test_results.json`](../test_report/local_test_results.json)；[`wsl_kmodel_results.json`](../test_report/wsl_kmodel_results.json)；[`browser_eval_results.json`](../test_report/browser_eval_results.json) |
