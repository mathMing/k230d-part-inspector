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
        </div>
      </div>
      <div class="toolbar-actions">
        <button class="ind-btn" :disabled="resetting" @click="handleResetDemo">
          {{ resetting ? "载入中..." : "载入演示数据集" }}
        </button>
        <button class="ind-btn primary" :disabled="!records.length" @click="exportCsvReport">
          导出 CSV 报表
        </button>
      </div>
    </div>

    <!-- 图表双分栏 -->
    <div class="charts-split">
      <div class="chart-pane">
        <div class="pane-head">
          <span class="pane-title">SPC 面积偏差控制图 (Area Deviation %)</span>
          <span class="pane-meta">UCL +12% · CL 0% · LCL -12%</span>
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
import { computed, h, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { NButton, NDataTable, NModal, NTag, useMessage } from "naive-ui";
import * as echarts from "echarts";
import { inspectorApi } from "../api/inspector";

const props = defineProps({
  records: { type: Array, default: () => [] },
});

const emit = defineEmits(["reload"]);
const message = useMessage();

const spcChartEl = ref(null);
const cycleChartEl = ref(null);
const resetting = ref(false);
const previewOpen = ref(false);
const previewSrc = ref("");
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
                previewTitle.value = `${row.timestamp || ""} · ${row.status} [${row.reason || "PASS"}]`;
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
  const labels = ordered.map((r, i) => `#${i + 1}`);
  const areas = ordered.map((r) => Number(r.area) || 0);
  const baseArea = areas.find((a) => a > 0) || 24000;
  const devs = ordered.map((r, idx) => {
    const a = areas[idx];
    if (!a) return 0;
    return Number((((a - baseArea) / baseArea) * 100).toFixed(2));
  });

  const maxAbsDev = Math.max(15, ...devs.map((v) => Math.abs(v)));
  const yLimit = Math.ceil(maxAbsDev * 1.15);

  spcChart.setOption({
    backgroundColor: "transparent",
    grid: { top: 28, right: 24, bottom: 26, left: 46 },
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      data: labels,
      axisLine: { lineStyle: { color: "#d0d5dd" } },
      axisLabel: { color: "#4b5563", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      min: -yLimit,
      max: yLimit,
      axisLabel: { color: "#4b5563", fontSize: 11, formatter: "{value}%" },
      splitLine: { lineStyle: { color: "#eef1f5" } },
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
          color: (p) => (Math.abs(p.value) > 12 ? "#dc2626" : "#16a34a"),
        },
        markLine: {
          silent: true,
          symbol: "none",
          label: { fontSize: 11, color: "#4b5563" },
          data: [
            { yAxis: 12, name: "UCL", lineStyle: { color: "#dc2626", type: "dashed" } },
            { yAxis: 0, name: "CL", lineStyle: { color: "#1d4ed8", type: "dotted" } },
            { yAxis: -12, name: "LCL", lineStyle: { color: "#dc2626", type: "dashed" } },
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
      axisLine: { lineStyle: { color: "#d0d5dd" } },
      axisLabel: { color: "#4b5563", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      axisLabel: { color: "#4b5563", fontSize: 11, formatter: "{value}ms" },
      splitLine: { lineStyle: { color: "#eef1f5" } },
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
  const header = ["timestamp", "source", "status", "reason", "area", "perim", "circularity", "aspect", "cycle_ms"];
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
  () => props.records,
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
  background: #f3f5f8;
  overflow-y: auto;
}

.view-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  background: #ffffff;
  border-bottom: 1px solid #e2e5ea;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.toolbar-title {
  font-size: 13px;
  font-weight: 600;
  color: #111827;
}

.toolbar-sep {
  color: #e2e5ea;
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
  color: #6b7280;
}

.kpi-val {
  font-family: var(--font-num);
  font-size: 13px;
  font-weight: 700;
  color: #111827;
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
}

.ind-btn {
  height: 30px;
  padding: 0 14px;
  border: 1px solid #d0d5dd;
  border-radius: 3px;
  background: #ffffff;
  color: #1f2937;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: inset 0 1px 0 rgba(0, 0, 0, 0.02);
  cursor: pointer;
}

.ind-btn:hover:not(:disabled) {
  background: #f8fafc;
  border-color: #1d4ed8;
  color: #1d4ed8;
}

.ind-btn.primary {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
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
  border-bottom: 1px solid #e2e5ea;
  background: #ffffff;
  flex-shrink: 0;
}

.chart-pane {
  display: flex;
  flex-direction: column;
  border-right: 1px solid #e2e5ea;
}

.chart-pane:last-child {
  border-right: none;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e5ea;
}

.pane-title {
  font-size: 12px;
  font-weight: 600;
  color: #374151;
}

.pane-meta {
  font-family: var(--font-num);
  font-size: 12px;
  color: #6b7280;
}

.chart-canvas {
  height: 220px;
  width: 100%;
}

.table-pane {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: #f3f5f8;
}

.table-wrap {
  padding: 12px 16px;
}

:deep(.mono-cell) {
  font-family: var(--font-num);
  font-size: 12px;
}

:deep(.muted-cell) {
  color: #9ca3af;
  font-size: 12px;
}

.modal-img {
  width: 100%;
  border-radius: 2px;
  border: 1px solid #e2e5ea;
  display: block;
}
</style>
