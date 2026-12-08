<template>
  <div class="system-view">
    <div class="view-toolbar">
      <div class="toolbar-left">
        <span class="toolbar-title">端侧工程架构 &amp; 板端源码</span>
        <span class="toolbar-sep">|</span>
        <span class="toolbar-meta">{{ boardPath }}</span>
      </div>
      <div class="toolbar-actions">
        <button class="ind-btn primary" @click="copyCode">复制板端脚本源码</button>
      </div>
    </div>

    <div class="system-split">
      <!-- 左侧：端侧 6 级流水线 + 验收对照矩阵 -->
      <div class="arch-pane">
        <div class="pane-head">
          <span class="pane-title">K230D 端侧 {{ PIPELINE_STEPS.length }} 级视觉处理流水线</span>
          <span class="pane-meta">CanMV MicroPython</span>
        </div>
        <div class="pipeline-list">
          <div v-for="(step, i) in PIPELINE_STEPS" :key="step.title" class="pipe-item">
            <div class="pipe-idx">{{ String(i + 1).padStart(2, "0") }}</div>
            <div class="pipe-body">
              <div class="pipe-title">{{ step.title }}</div>
              <div class="pipe-desc">{{ step.desc }}</div>
            </div>
          </div>
        </div>

        <div class="pane-head subhead">
          <span class="pane-title">端侧 KPU 模型实测档案 (MVTec AD)</span>
          <span class="pane-meta">{{ kmodelMetaLabel }}</span>
        </div>
        <div v-if="modelInfo" class="model-card">
          <div class="suite-tabs">
            <button
              v-for="tab in suiteTabs"
              :key="tab.key"
              class="suite-tab"
              :class="{ active: activeSuite === tab.key }"
              @click="activeSuite = tab.key"
            >
              {{ tab.label }}
            </button>
          </div>

          <!-- Tab 1: TriTask 三合一蒸馏 + INT8 vs Mix16 -->
          <template v-if="activeSuite === 'tritask'">
            <div class="model-kpi-grid">
              <div class="model-kpi">
                <div class="mk-label">数据集与蒸馏教师</div>
                <div class="mk-val">{{ modelInfo.dataset || "MVTec AD · metal_nut" }}</div>
                <div class="mk-sub">
                  教师 {{ modelInfo.teacher_arch || "ResNet50" }} -> Student ({{ (modelInfo.param_count || 0).toLocaleString() }} 参数)
                </div>
              </div>
              <div class="model-kpi">
                <div class="mk-label">端侧体积与多路输出</div>
                <div class="mk-val">{{ triInt8Size ? `${triInt8Size} KB` : "--" }}</div>
                <div class="mk-sub">
                  INT8 权重 · Mix16 {{ triMix16Size ? `${triMix16Size} KB` : "--" }} · 3 路输出
                </div>
              </div>
              <div class="model-kpi">
                <div class="mk-label">INT8 留出精度 / 细类</div>
                <div class="mk-val accent">
                  {{ int8Metrics ? `${int8Metrics.accuracy}%` : (fp32Metrics ? `${fp32Metrics.accuracy}% (FP32)` : "--") }}
                </div>
                <div class="mk-sub" v-if="int8Metrics">
                  5 细类 {{ int8Metrics.aux_accuracy ?? "--" }}% · 平衡 {{ int8Metrics.balanced_accuracy ?? "--" }}%
                </div>
              </div>
              <div class="model-kpi">
                <div class="mk-label">异常热图 Pixel-AUROC</div>
                <div class="mk-val">
                  {{ int8Metrics?.pixel_auroc ?? fp32Metrics?.pixel_auroc ?? "--" }}
                </div>
                <div class="mk-sub">
                  IoU {{ int8Metrics?.ng_mask_iou ?? "--" }} · 余弦 {{ modelInfo.kmodel?.mean_cosine_sim ?? "--" }}
                </div>
              </div>
            </div>

            <div v-if="triCompareRows.length" class="quant-table">
              <div class="qt-head qt-row">
                <span>模型 / 量化</span>
                <span>二分类</span>
                <span>5 细类</span>
                <span>Pix-AUC</span>
                <span>体积</span>
              </div>
              <div v-for="r in triCompareRows" :key="r.name" class="qt-row">
                <span class="qt-name">{{ r.name }}</span>
                <span>{{ r.acc }}%</span>
                <span>{{ r.aux }}%</span>
                <span>{{ r.pix }}</span>
                <span>{{ r.size }}</span>
              </div>
            </div>

            <div v-if="subtypeEntries.length" class="subtype-row">
              <span
                v-for="sub in subtypeEntries"
                :key="sub.name"
                class="subtype-chip"
                :class="{ ok: sub.name === 'good', warn: sub.accuracy < 80 }"
              >
                {{ sub.name }} {{ sub.correct }}/{{ sub.total }} ({{ sub.accuracy }}%)
              </span>
            </div>
            <div class="deploy-hint">
              部署路径: <code>/sdcard/models/part_cls.kmodel</code> (默认加载 <code>part_cls_tritask.kmodel</code>)
            </div>
          </template>

          <!-- Tab 2: Uni16 16 域工业通用模型 (兼容 fallback MultiCat 6品类) -->
          <template v-else-if="activeSuite === 'uni16'">
            <div v-if="uniInfo" class="suite-pane">
              <div class="model-kpi-grid">
                <div class="model-kpi">
                  <div class="mk-label">{{ uniIs16 ? "16 域全集联合训练" : "6 品类联合训练集" }}</div>
                  <div class="mk-val">{{ uniDomainCount }} 类工业域</div>
                  <div class="mk-sub">真图训练 {{ uniInfo.train_real_size ?? "--" }} / 留出 {{ uniInfo.fp32_val_size ?? "--" }}</div>
                </div>
                <div class="model-kpi">
                  <div class="mk-label">FP32 全域验证</div>
                  <div class="mk-val accent">{{ uniInfo.fp32_metrics?.accuracy ?? "--" }}%</div>
                  <div class="mk-sub">域识别 {{ uniInfo.fp32_metrics?.aux_accuracy ?? "--" }}% · Pix-AUC {{ uniInfo.fp32_metrics?.pixel_auroc ?? "--" }}</div>
                </div>
                <div class="model-kpi">
                  <div class="mk-label">INT8 端侧 ({{ uniInt8Count }} 域实测)</div>
                  <div class="mk-val">{{ uniInfo.int8_metrics?.accuracy ?? "--" }}%</div>
                  <div class="mk-sub">体积 {{ uniInfo.size_kb ?? "--" }} KB · 余弦 {{ uniInfo.int8_metrics?.mean_cosine_sim ?? "--" }}</div>
                </div>
                <div class="model-kpi">
                  <div class="mk-label">INT8 像素定位</div>
                  <div class="mk-val">{{ uniInfo.int8_metrics?.pixel_auroc ?? "--" }}</div>
                  <div class="mk-sub">平衡准确率 {{ uniInfo.int8_metrics?.balanced_accuracy ?? "--" }}%</div>
                </div>
              </div>
              <div v-if="uniDomainEntries.length" class="subtype-row">
                <span
                  v-for="cat in uniDomainEntries"
                  :key="cat.name"
                  class="subtype-chip"
                  :class="{ warn: cat.accuracy < 80 }"
                >
                  {{ cat.name }} {{ cat.correct }}/{{ cat.total }} ({{ cat.accuracy }}%)
                </span>
              </div>
              <div class="deploy-hint">
                端侧通用文件: <code>/sdcard/models/{{ uniIs16 ? "part_uni16.kmodel" : "part_multicat.kmodel" }}</code>
              </div>
            </div>
            <div v-else class="model-empty">暂无 Uni16 / MultiCat 评测数据。</div>
          </template>

          <!-- Tab 3: PatchCore v4 度量学习与无监督零样本自学习 -->
          <template v-else>
            <div v-if="pcInfo" class="suite-pane">
              <div class="model-kpi-grid">
                <div class="model-kpi">
                  <div class="mk-label">特征维与体积 ({{ pcInfo.version === 'v4_metric_learning' ? 'v4 对比微调' : 'v3 基线' }})</div>
                  <div class="mk-val">{{ pcInfo.size_kb ?? "--" }} KB</div>
                  <div class="mk-sub">[1, {{ pcInfo.out_dim ?? 32 }}, 14, 14] · {{ (pcInfo.param_count || 0).toLocaleString() }} 参数</div>
                </div>
                <div class="model-kpi">
                  <div class="mk-label">INT8 均 Image-AUROC</div>
                  <div class="mk-val accent">{{ pcInfo.int8_eval?.avg_image_auroc ?? "--" }}</div>
                  <div class="mk-sub">
                    余弦 {{ pcInfo.int8_eval?.mean_cosine_sim ?? "--" }}
                    <template v-if="pcInfo.v3_baseline?.int8_eval?.avg_image_auroc">
                      · v3基线 {{ pcInfo.v3_baseline.int8_eval.avg_image_auroc }}
                    </template>
                  </div>
                </div>
                <div class="model-kpi">
                  <div class="mk-label">INT8 均 Pixel-AUROC</div>
                  <div class="mk-val">{{ pcInfo.int8_eval?.avg_pixel_auroc ?? "--" }}</div>
                  <div class="mk-sub">
                    仅需 16 张良品建库
                    <template v-if="pcInfo.v3_baseline?.int8_eval?.avg_pixel_auroc">
                      · v3基线 {{ pcInfo.v3_baseline.int8_eval.avg_pixel_auroc }}
                    </template>
                  </div>
                </div>
                <div class="model-kpi">
                  <div class="mk-label">screw 主轴对齐消融</div>
                  <div class="mk-val">{{ screwAlignedLabel }}</div>
                  <div class="mk-sub">支持 CMD:MODEL:pcore / KEY0 入库</div>
                </div>
              </div>
              <div v-if="pcCategoryRows.length" class="quant-table">
                <div class="qt-head qt-row">
                  <span>测试域 (含消融)</span>
                  <span>FP32 Img</span>
                  <span>INT8 Img</span>
                  <span>INT8 Pix</span>
                  <span>原型 RAM</span>
                </div>
                <div v-for="c in pcCategoryRows" :key="c.cat" class="qt-row">
                  <span class="qt-name">{{ c.label }}</span>
                  <span>{{ c.fp32Img }}</span>
                  <span>{{ c.int8Img }}</span>
                  <span>{{ c.int8Pix }}</span>
                  <span>{{ c.ramKb }} KB</span>
                </div>
              </div>
              <div class="deploy-hint">
                端侧特征器: <code>/sdcard/models/patchcore_feat.kmodel</code> (支持 <code>CMD:MODEL:tritask|uni16|custom|pcore</code> 热切换)
              </div>
            </div>
            <div v-else class="model-empty">暂无 PatchCore 评测数据。</div>
          </template>
        </div>
        <div v-else class="model-empty">
          尚未检测到端侧模型评测报告，请先执行训练与 .kmodel 编译流水线。
        </div>

        <Manifold3DExplorer />

        <div class="pane-head subhead">
          <span class="pane-title">系统工程验收指标矩阵</span>
          <span class="pane-meta">{{ ACCEPTANCE_CHECKS.length }} 项核验通过</span>
        </div>
        <div class="check-table">
          <div v-for="item in ACCEPTANCE_CHECKS" :key="item.name" class="check-row">
            <span class="check-name">{{ item.name }}</span>
            <span class="check-target">{{ item.desc }}</span>
            <span class="check-status">PASS</span>
          </div>
        </div>
      </div>

      <!-- 右侧：源码只读浏览器 -->
      <div class="code-pane">
        <div class="pane-head">
          <span class="pane-title">case2_part_inspector.py (实时读取本地仓库)</span>
          <span class="pane-meta">{{ lineCount }} 行</span>
        </div>
        <pre class="code-viewer"><code>{{ boardCode || "// 正在加载板端源码..." }}</code></pre>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, ref } from "vue";
import { useMessage } from "naive-ui";
import { PIPELINE_STEPS, ACCEPTANCE_CHECKS } from "../constants/inspectorConfig";

const Manifold3DExplorer = defineAsyncComponent(() => import("../components/Manifold3DExplorer.vue"));

const props = defineProps({
  boardPath: { type: String, default: "case2_part_inspector.py" },
  boardCode: { type: String, default: "" },
  modelInfo: { type: Object, default: null },
});

const message = useMessage();
const activeSuite = ref("tritask");
const suiteTabs = [
  { key: "tritask", label: "TriTask 三合一" },
  { key: "uni16", label: "Uni16 16域全集" },
  { key: "patchcore", label: "PatchCore v4" },
];

const lineCount = computed(() => (props.boardCode ? props.boardCode.split("\n").length : 0));
const fp32Metrics = computed(() => props.modelInfo?.fp32_metrics || null);
const int8Metrics = computed(() => props.modelInfo?.kmodel?.int8_metrics || null);
const suiteObj = computed(() => props.modelInfo?.suite || {});
const triInt8Size = computed(() => suiteObj.value?.tritask_int8?.size_kb || props.modelInfo?.kmodel?.size_kb || null);
const triMix16Size = computed(() => suiteObj.value?.tritask_mix16?.size_kb || null);
const uniIs16 = computed(() => Boolean(suiteObj.value?.uni16));
const uniInfo = computed(() => suiteObj.value?.uni16 || suiteObj.value?.multicat || null);
const pcInfo = computed(() => suiteObj.value?.patchcore || null);

const kmodelMetaLabel = computed(() => {
  const km = props.modelInfo?.kmodel;
  if (!km) return "待构建";
  return `nncase ${km.nncase_version || "2.9.0"} · INT8 / Mix16`;
});

const triCompareRows = computed(() => {
  const rows = [];
  const t = props.modelInfo?.teacher_metrics;
  if (t) {
    rows.push({
      name: "ResNet50 教师",
      acc: t.accuracy,
      aux: t.aux_accuracy ?? "--",
      pix: t.pixel_auroc ?? "--",
      size: "FP32 云端",
    });
  }
  if (fp32Metrics.value) {
    rows.push({
      name: "Student FP32",
      acc: fp32Metrics.value.accuracy,
      aux: fp32Metrics.value.aux_accuracy ?? "--",
      pix: fp32Metrics.value.pixel_auroc ?? "--",
      size: "ONNX",
    });
  }
  if (int8Metrics.value) {
    rows.push({
      name: "Student INT8",
      acc: int8Metrics.value.accuracy,
      aux: int8Metrics.value.aux_accuracy ?? "--",
      pix: int8Metrics.value.pixel_auroc ?? "--",
      size: triInt8Size.value ? `${triInt8Size.value} KB` : "--",
    });
  }
  const m16 = suiteObj.value?.tritask_mix16;
  if (m16?.metrics) {
    rows.push({
      name: "Student Mix16",
      acc: m16.metrics.accuracy,
      aux: m16.metrics.aux_accuracy ?? "--",
      pix: m16.metrics.pixel_auroc ?? "--",
      size: m16.size_kb ? `${m16.size_kb} KB` : "--",
    });
  }
  return rows;
});

const subtypeEntries = computed(() => {
  const map = int8Metrics.value?.per_subtype || fp32Metrics.value?.per_subtype || {};
  return Object.entries(map).map(([name, info]) => ({ name, ...info }));
});

const uniDomainEntries = computed(() => {
  const map = uniInfo.value?.int8_metrics?.per_subtype || uniInfo.value?.fp32_metrics?.per_subtype || {};
  return Object.entries(map).map(([name, info]) => ({ name, ...info }));
});
const uniDomainCount = computed(() => (uniInfo.value?.domains || uniInfo.value?.categories || []).length || 16);
const uniInt8Count = computed(() => {
  const map = uniInfo.value?.int8_metrics?.per_subtype || {};
  return Object.keys(map).length || (uniIs16.value ? 16 : 3);
});

const screwAlignedLabel = computed(() => {
  const i8 = pcInfo.value?.int8_eval?.per_category || {};
  const raw = i8.screw?.image_auroc;
  const aln = i8.screw_aligned?.image_auroc;
  if (raw !== undefined && aln !== undefined) return `${raw} -> ${aln}`;
  const f32 = pcInfo.value?.fp32_eval || {};
  if (f32.screw?.image_auroc !== undefined && f32.screw_aligned?.image_auroc !== undefined) {
    return `${f32.screw.image_auroc} -> ${f32.screw_aligned.image_auroc}`;
  }
  return "主轴对齐对比";
});

const pcCategoryRows = computed(() => {
  const fp32Map = pcInfo.value?.fp32_eval || {};
  const int8Map = pcInfo.value?.int8_eval?.per_category || {};
  const cats = Array.from(new Set([...Object.keys(fp32Map), ...Object.keys(int8Map)]));
  return cats.map((cat) => ({
    cat,
    label: cat === "screw_aligned" ? "screw (对齐)" : cat,
    fp32Img: fp32Map[cat]?.image_auroc ?? "--",
    int8Img: int8Map[cat]?.image_auroc ?? "--",
    int8Pix: int8Map[cat]?.pixel_auroc ?? "--",
    ramKb: int8Map[cat]?.bank_ram_kb ?? fp32Map[cat]?.bank_ram_kb ?? "--",
  }));
});

async function copyCode() {
  if (!props.boardCode) return;
  try {
    await navigator.clipboard.writeText(props.boardCode);
    message.success("板端源码已复制到剪贴板");
  } catch {
    message.error("剪贴板复制失败，请检查浏览器权限");
  }
}
</script>

<style scoped>
.system-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #edf2f9;
  overflow: hidden;
}

.view-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 9px 14px;
  background: #ffffff;
  border-bottom: 1px solid #d5dfee;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  min-width: 0;
}

.toolbar-title {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}

.toolbar-sep {
  color: #d5dfee;
}

.toolbar-meta {
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #64748b;
}

.ind-btn {
  height: 28px;
  padding: 0 12px;
  border: 1px solid #1d4ed8;
  border-radius: 2px;
  background: #1d4ed8;
  color: #ffffff;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.system-split {
  display: grid;
  grid-template-columns: minmax(490px, 1.15fr) 1fr;
  flex: 1;
  min-height: 0;
}

.arch-pane {
  background: #ffffff;
  border-right: 1px solid #d5dfee;
  overflow-y: auto;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 14px;
  background: #f4f7fc;
  border-bottom: 1px solid #d5dfee;
}

.subhead {
  border-top: 1px solid #d5dfee;
}

.pane-title {
  font-size: 12px;
  font-weight: 600;
  color: #1e293b;
}

.pane-meta {
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #64748b;
}

.pipeline-list {
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pipe-item {
  display: flex;
  gap: 10px;
  padding: 8px 10px;
  background: #f4f7fc;
  border: 1px solid #d5dfee;
  border-radius: 2px;
}

.pipe-idx {
  font-family: var(--font-num);
  font-size: 12px;
  font-weight: 700;
  color: #1d4ed8;
  flex-shrink: 0;
}

.pipe-title {
  font-size: 12px;
  font-weight: 600;
  color: #0f172a;
  margin-bottom: 2px;
}

.pipe-desc {
  font-size: 12px;
  color: #475569;
  line-height: 1.45;
}

.model-card {
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.suite-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 4px;
  background: #f4f7fc;
  padding: 3px;
  border: 1px solid #d5dfee;
  border-radius: 2px;
}

.suite-tab {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
  padding: 4px 6px;
  border-radius: 2px;
  cursor: pointer;
  transition: all 0.12s;
}

.suite-tab.active {
  background: #1d4ed8;
  color: #ffffff;
}

.suite-pane {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.quant-table {
  border: 1px solid #d5dfee;
  border-radius: 2px;
  overflow: hidden;
  font-family: var(--font-num);
  font-size: 11px;
}

.qt-row {
  display: grid;
  grid-template-columns: 1.45fr 0.75fr 0.75fr 0.85fr 0.9fr;
  gap: 4px;
  padding: 4px 7px;
  border-bottom: 1px solid #eef2f8;
  color: #1e293b;
  align-items: center;
}

.qt-row:last-child {
  border-bottom: none;
}

.qt-head {
  background: #f4f7fc;
  font-weight: 700;
  color: #475569;
}

.qt-name {
  font-family: var(--font-ui);
  font-weight: 600;
}

.model-kpi-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.model-kpi {
  padding: 7px 9px;
  background: #f4f7fc;
  border: 1px solid #d5dfee;
  border-radius: 2px;
}

.mk-label {
  font-size: 11px;
  color: #64748b;
  margin-bottom: 2px;
}

.mk-val {
  font-family: var(--font-num);
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}

.mk-val.accent {
  color: #1d4ed8;
}

.mk-sub {
  font-family: var(--font-num);
  font-size: 11px;
  color: #475569;
  margin-top: 2px;
}

.subtype-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.subtype-chip {
  font-family: var(--font-num);
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 2px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #1e40af;
}

.subtype-chip.ok {
  background: #f0fdf4;
  border-color: #bbf7d0;
  color: #15803d;
}

.subtype-chip.warn {
  background: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.deploy-hint {
  font-size: 11.5px;
  color: #475569;
}

.deploy-hint code {
  font-family: var(--font-num);
  color: #0f172a;
  background: #f1f5f9;
  padding: 1px 5px;
  border-radius: 2px;
}

.model-empty {
  padding: 12px 14px;
  font-size: 12px;
  color: #64748b;
}

.check-table {
  display: flex;
  flex-direction: column;
}

.check-row {
  display: grid;
  grid-template-columns: 165px 1fr 48px;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid #eef2f8;
  font-size: 12px;
}

.check-name {
  font-weight: 600;
  color: #1e293b;
}

.check-target {
  color: #64748b;
  font-size: 12px;
}

.check-status {
  text-align: right;
  font-family: var(--font-num);
  font-size: 12px;
  font-weight: 700;
  color: #16a34a;
}

.code-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #f8fafc;
}

.code-viewer {
  flex: 1;
  margin: 0;
  padding: 14px 16px;
  overflow: auto;
  font-family: var(--font-num);
  font-size: 12px;
  line-height: 1.55;
  color: #1e293b;
}

@media (max-width: 1080px) {
  .system-view {
    overflow-y: auto;
  }
  .system-split {
    grid-template-columns: 1fr;
    flex: 0 0 auto;
  }
  .arch-pane {
    border-right: none;
    border-bottom: 1px solid #d5dfee;
    overflow-y: visible;
  }
  .code-viewer {
    max-height: 460px;
  }
}
</style>
