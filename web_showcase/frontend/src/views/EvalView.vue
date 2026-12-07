<template>
  <div class="eval-view">
    <div class="view-toolbar">
      <div class="toolbar-left">
        <span class="toolbar-title">F2-1 精度评测台 (20 样本基准 &amp; 本地批量评测)</span>
        <span class="toolbar-sep">|</span>
        <span class="toolbar-meta">当前使用检测台同步模板与动态公差</span>
      </div>
      <div class="toolbar-actions">
        <button class="ind-btn primary" :disabled="running" @click="runBuiltin20">
          {{ running ? "评测中..." : "运行 20 样本基准评测" }}
        </button>
        <button class="ind-btn" :disabled="running" @click="triggerFileInput">
          上传标注图片批量评测
        </button>
        <input
          ref="fileInputRef"
          type="file"
          multiple
          accept="image/*"
          style="display: none"
          @change="handleBatchFiles"
        />
      </div>
    </div>

    <div class="eval-split">
      <!-- 左侧汇总指标与混淆矩阵 -->
      <div class="eval-summary">
        <div class="pane-head">
          <span class="pane-title">评测指标汇总</span>
          <span class="pane-meta">{{ rows.length }} 样本</span>
        </div>
        <div class="kpi-grid">
          <div class="kpi-box">
            <div class="kpi-name">综合准确率</div>
            <div class="kpi-num accent">{{ summary.accuracy }}%</div>
          </div>
          <div class="kpi-box">
            <div class="kpi-name">误报率 (FP)</div>
            <div class="kpi-num">{{ summary.fpRate }}%</div>
          </div>
          <div class="kpi-box">
            <div class="kpi-name">漏检率 (FN)</div>
            <div class="kpi-num">{{ summary.fnRate }}%</div>
          </div>
          <div class="kpi-box">
            <div class="kpi-name">平均耗时</div>
            <div class="kpi-num">{{ summary.avgMs }} ms</div>
          </div>
        </div>

        <div class="pane-head subhead">
          <span class="pane-title">混淆矩阵 (Confusion Matrix)</span>
        </div>
        <div class="matrix-grid">
          <div class="matrix-cell tp">
            <div class="m-label">TP (真NG)</div>
            <div class="m-val">{{ summary.tp }}</div>
          </div>
          <div class="matrix-cell fn">
            <div class="m-label">FN (漏检)</div>
            <div class="m-val">{{ summary.fn }}</div>
          </div>
          <div class="matrix-cell fp">
            <div class="m-label">FP (误报)</div>
            <div class="m-val">{{ summary.fp }}</div>
          </div>
          <div class="matrix-cell tn">
            <div class="m-label">TN (真OK)</div>
            <div class="m-val">{{ summary.tn }}</div>
          </div>
        </div>
      </div>

      <!-- 右侧样本明细表 -->
      <div class="eval-table-pane">
        <div class="pane-head">
          <span class="pane-title">逐样本评测明细</span>
          <span class="pane-meta">文件命名含 ok / ng 自动解析真实标签</span>
        </div>
        <div class="table-wrap">
          <n-data-table
            size="small"
            :columns="columns"
            :data="rows"
            :pagination="{ pageSize: 12 }"
            :bordered="true"
            :single-line="false"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, h, ref } from "vue";
import { NDataTable, NTag, useMessage } from "naive-ui";
import { WORK_W, WORK_H, createDefaultRoi, evaluateFrame } from "../utils/visionEngine";

const props = defineProps({
  templateState: { type: Object, required: true },
  tol: { type: Object, required: true },
});

const message = useMessage();
const fileInputRef = ref(null);
const running = ref(false);
const rows = ref([]);

const BUILTIN_SUITE = [
  ...Array.from({ length: 8 }, (_, i) => ({
    name: `OK_standard_${i + 1}`,
    preset: "ok",
    lightBias: (i - 4) * 7,
    truth: "OK",
  })),
  ...Array.from({ length: 4 }, (_, i) => ({
    name: `NG_broken_edge_${i + 1}`,
    preset: "broken_edge",
    lightBias: (i - 1) * 8,
    truth: "NG",
  })),
  ...Array.from({ length: 4 }, (_, i) => ({
    name: `NG_missing_corner_${i + 1}`,
    preset: "missing",
    lightBias: (i - 1) * 8,
    truth: "NG",
  })),
  ...Array.from({ length: 2 }, (_, i) => ({
    name: `NG_oversize_${i + 1}`,
    preset: "oversize",
    lightBias: i * 10 - 5,
    truth: "NG",
  })),
  ...Array.from({ length: 2 }, (_, i) => ({
    name: `NG_skew_${i + 1}`,
    preset: "skew",
    lightBias: i * 10 - 5,
    truth: "NG",
  })),
];

const columns = [
  { title: "#", key: "idx", width: 48 },
  { title: "样本名称", key: "name", minWidth: 160 },
  {
    title: "真实标签",
    key: "truth",
    width: 84,
    render: (r) =>
      h(NTag, { size: "small", bordered: false, type: r.truth === "OK" ? "success" : "error" }, { default: () => r.truth }),
  },
  {
    title: "算法预测",
    key: "pred",
    width: 84,
    render: (r) =>
      h(NTag, { size: "small", bordered: false, type: r.pred === "OK" ? "success" : "error" }, { default: () => r.pred }),
  },
  {
    title: "一致性",
    key: "match",
    width: 76,
    render: (r) =>
      h(
        "span",
        { style: { color: r.truth === r.pred ? "#3fb950" : "#f85149", fontWeight: 700, fontSize: "12px" } },
        r.truth === r.pred ? "PASS" : "ERR"
      ),
  },
  { title: "判定依据", key: "reason", width: 130 },
  { title: "面积(px)", key: "area", width: 90 },
  { title: "耗时(ms)", key: "cycle_ms", width: 84 },
];

const summary = computed(() => {
  const total = rows.value.length;
  if (!total) {
    return { accuracy: "0.0", fpRate: "0.0", fnRate: "0.0", avgMs: "0.0", tp: 0, fn: 0, fp: 0, tn: 0 };
  }
  let tp = 0;
  let fn = 0;
  let fp = 0;
  let tn = 0;
  let msSum = 0;
  for (const r of rows.value) {
    msSum += Number(r.cycle_ms) || 0;
    if (r.truth === "NG" && r.pred === "NG") tp++;
    else if (r.truth === "NG" && r.pred === "OK") fn++;
    else if (r.truth === "OK" && r.pred === "NG") fp++;
    else if (r.truth === "OK" && r.pred === "OK") tn++;
  }
  const accuracy = (((tp + tn) / total) * 100).toFixed(1);
  const fpRate = ((fp / Math.max(1, fp + tn)) * 100).toFixed(1);
  const fnRate = ((fn / Math.max(1, tp + fn)) * 100).toFixed(1);
  const avgMs = (msSum / total).toFixed(1);
  return { accuracy, fpRate, fnRate, avgMs, tp, fn, fp, tn };
});

function makeOffscreenCtx() {
  const srcCanvas = document.createElement("canvas");
  srcCanvas.width = WORK_W;
  srcCanvas.height = WORK_H;
  const outCanvas = document.createElement("canvas");
  outCanvas.width = WORK_W;
  outCanvas.height = WORK_H;
  return {
    srcCtx: srcCanvas.getContext("2d", { willReadFrequently: true }),
    outCtx: outCanvas.getContext("2d"),
  };
}

function runBuiltin20() {
  running.value = true;
  const { srcCtx, outCtx } = makeOffscreenCtx();
  const roi = createDefaultRoi();
  const out = [];
  BUILTIN_SUITE.forEach((sample, idx) => {
    const res = evaluateFrame({
      srcCtx,
      outCtx,
      roi,
      tol: props.tol,
      preset: sample.preset,
      lightBias: sample.lightBias,
      useLightComp: true,
      showEdges: false,
      showSegs: false,
      uploadedImage: null,
      webcamActive: false,
      videoEl: null,
      templateState: props.templateState,
      dragBox: null,
      viewMode: "overlay",
    });
    out.push({
      idx: idx + 1,
      name: sample.name,
      truth: sample.truth,
      pred: res.status,
      reason: res.reason,
      area: res.area,
      cycle_ms: res.cycle_ms.toFixed(1),
    });
  });
  rows.value = out;
  running.value = false;
  message.success(`20 样本基准评测完成，准确率 ${summary.value.accuracy}%`);
}

function triggerFileInput() {
  fileInputRef.value?.click();
}

function parseTruthFromName(filename) {
  const stem = filename.replace(/\.[^.]+$/, "");
  if (/(^|[_\-\s])ok([_\-\s]|$)/i.test(stem)) return "OK";
  if (/(^|[_\-\s])ng([_\-\s]|$)|defect|broken|missing|skew|oversize/i.test(stem)) return "NG";
  return "NG";
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = reject;
      img.src = String(reader.result || "");
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

async function handleBatchFiles(e) {
  const files = Array.from(e.target.files || []);
  if (!files.length) return;
  running.value = true;
  const { srcCtx, outCtx } = makeOffscreenCtx();
  const roi = createDefaultRoi();
  const out = [];

  for (let i = 0; i < files.length; i++) {
    const file = files[i];
    try {
      const img = await loadImage(file);
      const res = evaluateFrame({
        srcCtx,
        outCtx,
        roi,
        tol: props.tol,
        preset: "ok",
        lightBias: 0,
        useLightComp: true,
        showEdges: false,
        showSegs: false,
        uploadedImage: img,
        webcamActive: false,
        videoEl: null,
        templateState: props.templateState,
        dragBox: null,
        viewMode: "overlay",
      });
      out.push({
        idx: i + 1,
        name: file.name,
        truth: parseTruthFromName(file.name),
        pred: res.status,
        reason: res.reason,
        area: res.area,
        cycle_ms: res.cycle_ms.toFixed(1),
      });
    } catch {
      // 跳过无法解析的图像
    }
  }
  rows.value = out;
  running.value = false;
  e.target.value = "";
  message.success(`已评测 ${out.length} 张本地样本，准确率 ${summary.value.accuracy}%`);
}
</script>

<style scoped>
.eval-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #121418;
  overflow: hidden;
}

.view-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  background: #181b21;
  border-bottom: 1px solid #2b303a;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.toolbar-title {
  font-size: 13px;
  font-weight: 600;
  color: #e2e6ee;
}

.toolbar-sep {
  color: #2b303a;
}

.toolbar-meta {
  font-size: 11px;
  color: #8b949e;
}

.toolbar-actions {
  display: flex;
  gap: 8px;
}

.ind-btn {
  height: 30px;
  padding: 0 14px;
  border: 1px solid #38404d;
  border-radius: 3px;
  background: #21262d;
  color: #e6edf3;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
  cursor: pointer;
}

.ind-btn.primary {
  background: #1f6feb;
  border-color: #2b7de9;
  color: #ffffff;
}

.eval-split {
  display: grid;
  grid-template-columns: 310px 1fr;
  flex: 1;
  min-height: 0;
}

.eval-summary {
  background: #181b21;
  border-right: 1px solid #2b303a;
  display: flex;
  flex-direction: column;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: #15181e;
  border-bottom: 1px solid #2b303a;
}

.subhead {
  border-top: 1px solid #2b303a;
}

.pane-title {
  font-size: 12px;
  font-weight: 600;
  color: #c9d1d9;
}

.pane-meta {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  color: #8b949e;
}

.kpi-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1px;
  background: #2b303a;
}

.kpi-box {
  background: #181b21;
  padding: 14px 12px;
}

.kpi-name {
  font-size: 11px;
  color: #8b949e;
  margin-bottom: 4px;
}

.kpi-num {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 18px;
  font-weight: 700;
  color: #e2e6ee;
}

.kpi-num.accent {
  color: #58a6ff;
}

.matrix-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  padding: 12px;
}

.matrix-cell {
  padding: 12px;
  border: 1px solid #2b303a;
  border-radius: 2px;
  background: #121418;
}

.matrix-cell.tp,
.matrix-cell.tn {
  border-left: 3px solid #2ea043;
}

.matrix-cell.fn,
.matrix-cell.fp {
  border-left: 3px solid #da3633;
}

.m-label {
  font-size: 11px;
  color: #8b949e;
}

.m-val {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 20px;
  font-weight: 700;
  color: #e2e6ee;
  margin-top: 4px;
}

.eval-table-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow-y: auto;
}

.table-wrap {
  padding: 12px 16px;
}
</style>
