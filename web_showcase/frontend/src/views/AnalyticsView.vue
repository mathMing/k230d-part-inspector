<template>
  <div class="analytics-view">
    <!-- 顶部工业工具条 -->
    <div class="view-toolbar">
      <div class="toolbar-left">
        <span class="toolbar-title">SPC 统计过程控制 &amp; 检测台账</span>
        <span class="toolbar-sep">|</span>
        <div class="kpi-strip">
          <span class="kpi-item">
            <span class="kpi-label">样本总数</span>
            <span class="kpi-val">{{ records.length }}</span>
          </span>
          <span class="kpi-item">
            <span class="kpi-label">OK</span>
            <span class="kpi-val ok">{{ okCount }}</span>
          </span>
          <span class="kpi-item">
            <span class="kpi-label">NG</span>
            <span class="kpi-val ng">{{ ngCount }}</span>
          </span>
          <span class="kpi-item">
            <span class="kpi-label">良率</span>
            <span class="kpi-val accent">{{ yieldRate }}%</span>
          </span>
          <span class="kpi-item" :title="cpkStats.tooltip">
            <span class="kpi-label">Cp / Cpk</span>
            <span class="kpi-val" :class="cpkStats.cls">{{ cpkStats.cp }} / {{ cpkStats.cpk }}</span>
          </span>
        </div>
      </div>
      <div class="toolbar-actions">
        <button
          type="button"
          class="ind-btn"
          :class="{ primary: chartViewMode === '2d' }"
          @click="chartViewMode = '2d'"
        >
          2D SPC 控制图
        </button>
        <button
          type="button"
          class="ind-btn"
          :class="{ primary: chartViewMode === '3d' }"
          @click="chartViewMode = '3d'"
        >
          3D 公差包络体
        </button>
        <button class="ind-btn" :disabled="resetting" @click="handleResetDemo">
          {{ resetting ? "载入中..." : "载入演示数据集" }}
        </button>
        <button class="ind-btn primary" :disabled="!records.length" @click="exportCsvReport">
          导出 CSV 报表
        </button>
      </div>
    </div>

    <!-- 图表双分栏 / 3D 公差包络 -->
    <div v-show="chartViewMode === '2d'" class="charts-split">
      <div class="chart-pane">
        <div class="pane-head">
          <span class="pane-title">SPC 面积偏差控制图 (Area Deviation %)</span>
          <span class="pane-meta" :style="{ color: nelsonDiag.hasAlert ? '#dc2626' : '#16a34a' }">
            {{ nelsonDiag.summary }} · UCL ±{{ areaLimitPct }}%
          </span>
        </div>
        <div ref="spcChartEl" class="chart-canvas" />
      </div>
      <div class="chart-pane">
        <div class="pane-head">
          <span class="pane-title">单帧处理耗时趋势 (Cycle Time ms)</span>
          <span class="pane-meta">均值 {{ avgCycle }} ms</span>
        </div>
        <div ref="cycleChartEl" class="chart-canvas" />
      </div>
    </div>
    <ToleranceHull3D
      v-if="chartViewMode === '3d'"
      :records="records"
      :area-ratio="Number(tol?.areaRatio || 0.12)"
      :circ-diff="Number(tol?.circDiff || 0.18)"
      @select-record="onSelectHullRecord"
    />

    <!-- 历史台账数据表 -->
    <div class="table-pane">
      <div class="pane-head">
        <span class="pane-title">检测历史台账 ({{ records.length }} 条)</span>
        <span class="pane-meta">点击“预览”可放大查看存档帧</span>
      </div>
      <div class="table-wrap">
        <n-data-table
          size="small"
          :columns="columns"
          :data="records"
          :pagination="{ pageSize: 10 }"
          :scroll-x="860"
          :bordered="true"
          :single-line="false"
        />
      </div>
    </div>

    <n-modal v-model:show="previewOpen" preset="card" :title="previewTitle" style="width: 720px">
      <img v-if="previewSrc" :src="previewSrc" class="modal-img" alt="存档截图" />
    </n-modal>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, h, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { NButton, NDataTable, NModal, NTag, useMessage } from "naive-ui";
import * as echarts from "echarts";
import { inspectorApi } from "../api/inspector";

const ToleranceHull3D = defineAsyncComponent(() => import("../components/ToleranceHull3D.vue"));

const props = defineProps({
  records: { type: Array, default: () => [] },
  tol: { type: Object, default: () => ({ areaRatio: 0.12 }) },
});

const emit = defineEmits(["reload"]);
const message = useMessage();

const areaLimitPct = computed(() => Math.round((Number(props.tol?.areaRatio) || 0.12) * 100));

const spcChartEl = ref(null);
const cycleChartEl = ref(null);
const chartViewMode = ref("2d");
const resetting = ref(false);
const previewOpen = ref(false);
const previewSrc = ref("");

function onSelectHullRecord(rec) {
  if (!rec) return;
  if (rec.image_url || rec.image_data) {
    previewSrc.value = rec.image_url || rec.image_data;
    previewTitle.value = `${rec.part_code ? rec.part_code + " · " : ""}${rec.timestamp || ""} · ${rec.status} [${rec.reason || "PASS"}]`;
    previewOpen.value = true;
  } else {
    message.info(`样本 ${rec.part_code || rec.seq_id}: ${rec.status} (${rec.reason || "PASS"})`);
  }
}
const previewTitle = ref("");

let spcChart = null;
let cycleChart = null;

const okCount = computed(() => props.records.filter((r) => r.status === "OK").length);
const ngCount = computed(() => props.records.filter((r) => r.status !== "OK").length);
const yieldRate = computed(() =>
  props.records.length ? ((okCount.value / props.records.length) * 100).toFixed(1) : "0.0"
);
const avgCycle = computed(() => {
  if (!props.records.length) return "0.0";
  const sum = props.records.reduce((acc, r) => acc + (Number(r.cycle_ms) || 0), 0);
  return (sum / props.records.length).toFixed(1);
});

const devSeries = computed(() => {
  const ordered = [...props.records].slice(0, 40).reverse();
  const areas = ordered.map((r) => Number(r.area) || 0);
  const okBase = ordered.find((r) => r.status === "OK" && Number(r.area) > 0);
  const baseArea = (okBase ? Number(okBase.area) : areas.find((a) => a > 0)) || 24000;
  return ordered.map((r, idx) => {
    const a = areas[idx];
    if (!a) return 0;
    return Number((((a - baseArea) / baseArea) * 100).toFixed(2));
  });
});

const cpkStats = computed(() => {
  const devs = devSeries.value;
  const limit = areaLimitPct.value;
  if (devs.length < 2) {
    return { cp: "--", cpk: "--", cls: "accent", tooltip: "样本不足 2 件，暂无法评估 Cpk" };
  }
  const okDevs = devs.filter((d) => Math.abs(d) <= limit * 1.15);
  const arr = okDevs.length >= 2 ? okDevs : devs;
  const mean = arr.reduce((s, v) => s + v, 0) / arr.length;
  const variance = arr.reduce((s, v) => s + (v - mean) * (v - mean), 0) / Math.max(1, arr.length - 1);
  const sigma = Math.max(0.25, Math.sqrt(variance));
  const cp = (2 * limit) / (6 * sigma);
  const cpk = Math.max(0, Math.min((limit - mean) / (3 * sigma), (mean + limit) / (3 * sigma)));
  const cls = cpk >= 1.33 ? "ok" : cpk >= 1.0 ? "accent" : "ng";
  const grade = cpk >= 1.33 ? "制程充裕" : cpk >= 1.0 ? "临界受控" : "能力不足";
  return {
    cp: cp.toFixed(2),
    cpk: cpk.toFixed(2),
    cls,
    tooltip: `${grade} (sigma=${sigma.toFixed(2)}%, mu=${mean.toFixed(2)}%, USL/LSL=±${limit}%)`,
  };
});

const nelsonDiag = computed(() => {
  const devs = devSeries.value;
  const limit = areaLimitPct.value;
  if (!devs.length) {
    return { hasAlert: false, summary: "Nelson: 待采样" };
  }
  let r1 = 0;
  let r2 = false;
  let r3 = false;
  let posRun = 0;
  let negRun = 0;
  let incRun = 1;
  let decRun = 1;
  for (let i = 0; i < devs.length; i++) {
    const v = devs[i];
    if (Math.abs(v) > limit) r1++;
    if (v > 0) {
      posRun++;
      negRun = 0;
    } else if (v < 0) {
      negRun++;
      posRun = 0;
    } else {
      posRun = 0;
      negRun = 0;
    }
    if (posRun >= 7 || negRun >= 7) r2 = true;
    if (i > 0) {
      if (v > devs[i - 1]) {
        incRun++;
        decRun = 1;
      } else if (v < devs[i - 1]) {
        decRun++;
        incRun = 1;
      } else {
        incRun = 1;
        decRun = 1;
      }
      if (incRun >= 6 || decRun >= 6) r3 = true;
    }
  }
  const alerts = [];
  if (r1 > 0) alerts.push(`R1超限(${r1})`);
  if (r2) alerts.push("R2连续7点同侧");
  if (r3) alerts.push("R3连续6点趋势");
  return {
    hasAlert: alerts.length > 0,
    summary: alerts.length ? `Nelson 告警: ${alerts.join(" · ")}` : "Nelson 准则: 受控稳态",
  };
});

const columns = [
  {
    title: "时间",
    key: "timestamp",
    width: 155,
    render: (row) => h("span", { class: "mono-cell" }, row.timestamp || "--"),
  },
  {
    title: "来源",
    key: "source",
    width: 82,
    render: (row) =>
      h(
        NTag,
        { size: "small", bordered: false, type: row.source === "k230d" ? "info" : "default" },
        { default: () => (row.source === "k230d" ? "K230D" : "WEB") }
      ),
  },
  {
    title: "判定",
    key: "status",
    width: 72,
    render: (row) =>
      h(
        NTag,
        { size: "small", bordered: false, type: row.status === "OK" ? "success" : "error" },
        { default: () => row.status || "NG" }
      ),
  },
  {
    title: "原因/规则",
    key: "reason",
    width: 140,
    render: (row) => h("span", { class: "mono-cell" }, row.reason || "PASS"),
  },
  {
    title: "面积 (px)",
    key: "area",
    width: 95,
    render: (row) => h("span", { class: "mono-cell" }, String(row.area ?? "--")),
  },
  {
    title: "圆度",
    key: "circularity",
    width: 75,
    render: (row) => h("span", { class: "mono-cell" }, Number(row.circularity || 0).toFixed(3)),
  },
  {
    title: "纵横比",
    key: "aspect",
    width: 80,
    render: (row) => h("span", { class: "mono-cell" }, Number(row.aspect || 0).toFixed(2)),
  },
  {
    title: "直线度(px)",
    key: "straightness",
    width: 88,
    render: (row) => h("span", { class: "mono-cell" }, Number(row.straightness || 0).toFixed(1)),
  },
  {
    title: "耗时 (ms)",
    key: "cycle_ms",
    width: 85,
    render: (row) => h("span", { class: "mono-cell" }, Number(row.cycle_ms || 0).toFixed(1)),
  },
  {
    title: "操作",
    key: "actions",
    width: 76,
    render: (row) =>
      row.image_url || row.image_data
        ? h(
            NButton,
            {
              size: "tiny",
              secondary: true,
              onClick: () => {
                previewSrc.value = row.image_url || row.image_data;
                previewTitle.value = `${row.part_code ? row.part_code + " · " : ""}${row.timestamp || ""} · ${row.status} [${row.reason || "PASS"}]`;
                previewOpen.value = true;
              },
            },
            { default: () => "预览" }
          )
        : h("span", { class: "muted-cell" }, "无图"),
  },
];

function renderCharts() {
  if (!spcChartEl.value || !cycleChartEl.value) return;
  if (!spcChart) spcChart = echarts.init(spcChartEl.value);
  if (!cycleChart) cycleChart = echarts.init(cycleChartEl.value);

  const ordered = [...props.records].slice(0, 40).reverse();
  const openRecordPreview = (params) => {
    const rec = ordered[params.dataIndex];
    if (!rec) return;
    if (rec.image_url || rec.image_data) {
      previewSrc.value = rec.image_url || rec.image_data;
      previewTitle.value = `${rec.part_code ? rec.part_code + " · " : ""}${rec.timestamp || ""} · ${rec.status} [${rec.reason || "PASS"}]`;
      previewOpen.value = true;
    } else {
      message.info("该样本未附带图像存档");
    }
  };
  spcChart.off("click");
  spcChart.on("click", openRecordPreview);
  cycleChart.off("click");
  cycleChart.on("click", openRecordPreview);
  const labels = ordered.map((r, i) => r.part_code || `#${i + 1}`);
  const areas = ordered.map((r) => Number(r.area) || 0);
  const okBase = ordered.find((r) => r.status === "OK" && Number(r.area) > 0);
  const baseArea = (okBase ? Number(okBase.area) : areas.find((a) => a > 0)) || 24000;
  const devs = ordered.map((r, idx) => {
    const a = areas[idx];
    if (!a) return 0;
    return Number((((a - baseArea) / baseArea) * 100).toFixed(2));
  });

  const limit = areaLimitPct.value;
  const maxAbsDev = Math.max(limit + 3, ...devs.map((v) => Math.abs(v)));
  const yLimit = Math.ceil(maxAbsDev * 1.15);

  spcChart.setOption({
    backgroundColor: "transparent",
    grid: { top: 28, right: 24, bottom: 26, left: 46 },
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      data: labels,
      axisLine: { lineStyle: { color: "#cbd7ea" } },
      axisLabel: { color: "#475569", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      min: -yLimit,
      max: yLimit,
      axisLabel: { color: "#475569", fontSize: 11, formatter: "{value}%" },
      splitLine: { lineStyle: { color: "#eef2f8" } },
    },
    series: [
      {
        name: "面积偏差%",
        type: "line",
        data: devs,
        smooth: false,
        symbolSize: 6,
        lineStyle: { color: "#1d4ed8", width: 2 },
        itemStyle: {
          color: (p) => (Math.abs(p.value) > limit ? "#dc2626" : "#16a34a"),
        },
        markLine: {
          silent: true,
          symbol: "none",
          label: { fontSize: 11, color: "#475569" },
          data: [
            { yAxis: limit, name: "UCL", lineStyle: { color: "#dc2626", type: "dashed" } },
            { yAxis: 0, name: "CL", lineStyle: { color: "#1d4ed8", type: "dotted" } },
            { yAxis: -limit, name: "LCL", lineStyle: { color: "#dc2626", type: "dashed" } },
          ],
        },
      },
    ],
  });

  const cycles = ordered.map((r) => Number(r.cycle_ms) || 0);
  cycleChart.setOption({
    backgroundColor: "transparent",
    grid: { top: 28, right: 20, bottom: 26, left: 44 },
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      data: labels,
      axisLine: { lineStyle: { color: "#cbd7ea" } },
      axisLabel: { color: "#475569", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      axisLabel: { color: "#475569", fontSize: 11, formatter: "{value}ms" },
      splitLine: { lineStyle: { color: "#eef2f8" } },
    },
    series: [
      {
        name: "耗时 (ms)",
        type: "bar",
        barMaxWidth: 18,
        data: cycles,
        itemStyle: { color: "#2563eb", borderRadius: [2, 2, 0, 0] },
      },
    ],
  });
}

async function handleResetDemo() {
  resetting.value = true;
  try {
    await inspectorApi.resetDemo();
    message.success("已载入演示检测台账");
    emit("reload");
  } catch (err) {
    message.error("载入演示数据失败: " + err.message);
  } finally {
    resetting.value = false;
  }
}

function exportCsvReport() {
  const header = ["timestamp", "source", "status", "reason", "area", "perim", "circularity", "aspect", "straightness", "cycle_ms"];
  const rows = props.records.map((r) =>
    header.map((k) => `"${String(r[k] ?? "").replace(/"/g, '""')}"`).join(",")
  );
  const csv = "\uFEFF" + [header.join(","), ...rows].join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `k230d_spc_ledger_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

function handleResize() {
  spcChart?.resize();
  cycleChart?.resize();
}

watch(
  [() => props.records, areaLimitPct],
  async () => {
    await nextTick();
    renderCharts();
  },
  { deep: true }
);

onMounted(async () => {
  await nextTick();
  renderCharts();
  window.addEventListener("resize", handleResize);
});

onBeforeUnmount(() => {
  window.removeEventListener("resize", handleResize);
  spcChart?.dispose();
  cycleChart?.dispose();
});
</script>

<style scoped>
.analytics-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #edf2f9;
  overflow-y: auto;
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
  gap: 12px;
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

.kpi-strip {
  display: flex;
  align-items: center;
  gap: 14px;
}

.kpi-item {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
}

.kpi-label {
  font-size: 12px;
  color: #64748b;
}

.kpi-val {
  font-family: var(--font-num);
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}

.kpi-val.ok {
  color: #16a34a;
}

.kpi-val.ng {
  color: #dc2626;
}

.kpi-val.accent {
  color: #1d4ed8;
}

.toolbar-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
  flex-wrap: wrap;
}

.ind-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 28px;
  padding: 0 12px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #ffffff;
  color: #1e293b;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.ind-btn:hover:not(:disabled) {
  background: #f4f7fc;
  border-color: #1d4ed8;
  color: #1d4ed8;
}

.ind-btn.primary {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
  font-weight: 600;
}

.ind-btn.primary:hover:not(:disabled) {
  background: #1e40af;
  border-color: #1e40af;
  color: #ffffff;
}

.ind-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.charts-split {
  display: grid;
  grid-template-columns: 1fr 1fr;
  border-bottom: 1px solid #d5dfee;
  background: #ffffff;
  flex-shrink: 0;
}

.chart-pane {
  display: flex;
  flex-direction: column;
  border-right: 1px solid #d5dfee;
}

.chart-pane:last-child {
  border-right: none;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 14px;
  background: #f4f7fc;
  border-bottom: 1px solid #d5dfee;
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

.chart-canvas {
  height: 220px;
  width: 100%;
}

.table-pane {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: #edf2f9;
}

.table-wrap {
  padding: 12px 14px;
  overflow-x: auto;
}

@media (max-width: 1080px) {
  .charts-split {
    grid-template-columns: 1fr;
  }
  .chart-pane {
    border-right: none;
    border-bottom: 1px solid #d5dfee;
  }
}

:deep(.mono-cell) {
  font-family: var(--font-num);
  font-size: 12px;
}

:deep(.muted-cell) {
  color: #64748b;
  font-size: 12px;
}

.modal-img {
  width: 100%;
  border-radius: 2px;
  border: 1px solid #d5dfee;
  display: block;
}
</style>
