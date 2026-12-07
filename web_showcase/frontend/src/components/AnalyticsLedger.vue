<template>
  <div>
    <div class="kpi-row">
      <n-card size="small"><div class="muted">累计质检归档 (F2-3)</div><div class="kpi-val mono">{{ records.length }}</div></n-card>
      <n-card size="small"><div class="muted">综合合格率</div><div class="kpi-val mono green">{{ yieldRate }}%</div></n-card>
      <n-card size="small"><div class="muted">平均单件节拍</div><div class="kpi-val mono blue">{{ avgCycle }} ms</div></n-card>
      <n-card size="small"><div class="muted">不合格拦截数</div><div class="kpi-val mono red">{{ ngCount }}</div></n-card>
    </div>

    <div class="charts-row">
      <n-card size="small" :title="chartMode === 'spc' ? '面积 SPC 过程控制图 (px · ±12% UCL/LCL)' : '单件处理节拍趋势 (ms)'">
        <template #header-extra>
          <n-button-group size="tiny">
            <n-button :type="chartMode === 'spc' ? 'primary' : 'default'" @click="chartMode = 'spc'; renderCharts()">面积 SPC</n-button>
            <n-button :type="chartMode === 'cycle' ? 'primary' : 'default'" @click="chartMode = 'cycle'; renderCharts()">节拍趋势</n-button>
          </n-button-group>
        </template>
        <div ref="lineChartRef" class="chart-box" />
      </n-card>
      <n-card size="small" title="缺陷类型分布统计">
        <div ref="pieChartRef" class="chart-box" />
      </n-card>
    </div>

    <n-card size="small" title="批量件唯一编号追溯台账 (qc_log.csv)">
      <template #header-extra>
        <n-space size="small">
          <n-button size="small" type="success" @click="exportReport">生成质检报告</n-button>
          <n-button size="small" @click="resetDemo">恢复初始演示数据</n-button>
          <n-button size="small" type="primary" tag="a" href="/api/export-csv">导出 CSV 台账</n-button>
        </n-space>
      </template>

      <n-data-table
        size="small"
        :columns="columns"
        :data="reversedRecords"
        :pagination="{ pageSize: 10 }"
        :scroll-x="960"
      />
    </n-card>

    <n-modal v-model:show="modalVisible" preset="card" :title="modalTitle" style="width: 680px">
      <img :src="modalUrl" style="width:100%;max-height:460px;object-fit:contain;background:#0d0f12;border-radius:4px" />
      <div class="muted mono" style="margin-top:8px">{{ modalMeta }}</div>
    </n-modal>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted, h } from "vue";
import { NButton, NTag, useMessage } from "naive-ui";
import * as echarts from "echarts";

const props = defineProps({ records: { type: Array, required: true } });
const emit = defineEmits(["reload"]);
const msg = useMessage();

const lineChartRef = ref(null);
const pieChartRef = ref(null);
const chartMode = ref("spc");
let lineChart = null;
let pieChart = null;

const modalVisible = ref(false);
const modalUrl = ref("");
const modalTitle = ref("");
const modalMeta = ref("");

const reversedRecords = computed(() => [...props.records].reverse());
const okCount = computed(() => props.records.filter((r) => r.status === "OK").length);
const ngCount = computed(() => props.records.length - okCount.value);
const yieldRate = computed(() => (props.records.length ? ((okCount.value * 100) / props.records.length).toFixed(1) : "--"));
const avgCycle = computed(() =>
  props.records.length ? (props.records.reduce((s, r) => s + r.cycle_ms, 0) / props.records.length).toFixed(1) : "0.0"
);

const srcMap = { k230d: "K230D真机", sim: "网页仿真", demo: "示范样本" };

const columns = [
  { title: "流水号", key: "seq_id", width: 70, render: (r) => `#${r.seq_id}` },
  { title: "件号", key: "part_code", width: 90, render: (r) => h("code", r.part_code) },
  { title: "时间 / Tick", key: "timestamp", width: 150 },
  {
    title: "判定",
    key: "status",
    width: 75,
    render: (r) => h(NTag, { size: "small", type: r.status === "OK" ? "success" : "error" }, { default: () => r.status })
  },
  { title: "原因", key: "reason", width: 105 },
  { title: "面积", key: "area", width: 80 },
  { title: "周长", key: "perim", width: 75 },
  { title: "圆度", key: "circularity", width: 75, render: (r) => Number(r.circularity).toFixed(3) },
  { title: "棱边", key: "seg_cnt", width: 65 },
  { title: "耗时", key: "cycle_ms", width: 80, render: (r) => `${Number(r.cycle_ms).toFixed(1)}ms` },
  { title: "来源", key: "source", width: 85, render: (r) => srcMap[r.source] || r.source },
  {
    title: "留证",
    key: "image_file",
    width: 75,
    render: (r) =>
      r.image_file
        ? h(
            NButton,
            {
              size: "tiny",
              onClick: () => {
                modalUrl.value = `/qc_images/${r.image_file}`;
                modalTitle.value = `${r.part_code} (${r.status} · ${r.reason})`;
                modalMeta.value = `面积:${r.area} 周长:${r.perim} 圆度:${r.circularity} 耗时:${r.cycle_ms}ms`;
                modalVisible.value = true;
              }
            },
            { default: () => "查看" }
          )
        : "--"
  }
];

function renderCharts() {
  if (!lineChart || !pieChart) return;
  const items = props.records.slice(-20);
  if (chartMode.value === "spc") {
    const okSample = items.find((x) => x.status === "OK" && x.area > 0) || items[0];
    const cl = okSample ? okSample.area : 36000;
    const ucl = Math.round(cl * 1.12);
    const lcl = Math.round(cl * 0.88);
    const allAreas = items.map((x) => x.area).filter((v) => v > 0);
    const yMin = Math.floor(Math.min(lcl, ...(allAreas.length ? allAreas : [lcl])) * 0.96);
    const yMax = Math.ceil(Math.max(ucl, ...(allAreas.length ? allAreas : [ucl])) * 1.04);
    lineChart.setOption(
      {
        backgroundColor: "transparent",
        grid: { left: 54, right: 64, top: 24, bottom: 26 },
        tooltip: { trigger: "axis" },
        xAxis: { type: "category", data: items.map((x) => x.part_code), axisLabel: { color: "#8b93a6", fontSize: 11 } },
        yAxis: {
          type: "value",
          min: yMin,
          max: yMax,
          axisLabel: { color: "#8b93a6", fontSize: 11 },
          splitLine: { lineStyle: { color: "#272b36" } }
        },
        series: [
          {
            name: "轮廓面积(px)",
            type: "line",
            data: items.map((x) => ({
              value: x.area,
              itemStyle: { color: x.status === "OK" ? "#2ea043" : "#da3633" }
            })),
            lineStyle: { color: "#2b7de9", width: 2 },
            symbolSize: 7,
            markLine: items.length
              ? {
                  symbol: "none",
                  label: { fontSize: 10, color: "#8b93a6" },
                  data: [
                    { yAxis: ucl, name: "UCL", lineStyle: { color: "#da3633", type: "dashed" }, label: { formatter: "UCL +12%" } },
                    { yAxis: cl, name: "CL", lineStyle: { color: "#2ea043", type: "dotted" }, label: { formatter: "CL 基准" } },
                    { yAxis: lcl, name: "LCL", lineStyle: { color: "#da3633", type: "dashed" }, label: { formatter: "LCL -12%" } }
                  ]
                }
              : undefined
          }
        ]
      },
      true
    );
  } else {
    const avgMs = items.length ? (items.reduce((s, x) => s + x.cycle_ms, 0) / items.length).toFixed(1) : 0;
    lineChart.setOption(
      {
        backgroundColor: "transparent",
        grid: { left: 42, right: 44, top: 24, bottom: 26 },
        tooltip: { trigger: "axis" },
        xAxis: { type: "category", data: items.map((x) => x.part_code), axisLabel: { color: "#8b93a6", fontSize: 11 } },
        yAxis: { type: "value", axisLabel: { color: "#8b93a6", fontSize: 11 }, splitLine: { lineStyle: { color: "#272b36" } } },
        series: [
          {
            name: "节拍(ms)",
            type: "line",
            data: items.map((x) => ({
              value: x.cycle_ms,
              itemStyle: { color: x.status === "OK" ? "#2ea043" : "#da3633" }
            })),
            lineStyle: { color: "#2b7de9", width: 2 },
            symbolSize: 7,
            markLine: items.length
              ? {
                  symbol: "none",
                  data: [{ yAxis: avgMs, lineStyle: { color: "#d29922", type: "dashed" }, label: { formatter: `均值 ${avgMs}ms`, color: "#d29922", fontSize: 10 } }]
                }
              : undefined
          }
        ]
      },
      true
    );
  }

  const counts = {};
  for (const r of props.records) counts[r.reason] = (counts[r.reason] || 0) + 1;
  const palette = { PASS: "#2ea043", DEFECT_LOC: "#da3633", EDGE_NG: "#d29922", AREA_NG: "#8957e5", PERIM_NG: "#db61a2", CIRC_NG: "#2b7de9" };
  pieChart.setOption({
    backgroundColor: "transparent",
    tooltip: { trigger: "item" },
    legend: { right: 10, top: "middle", orient: "vertical", textStyle: { color: "#c9d1d9", fontSize: 11 } },
    series: [
      {
        type: "pie",
        radius: ["45%", "72%"],
        center: ["34%", "50%"],
        label: { show: false },
        data: Object.entries(counts).map(([name, value]) => ({
          name,
          value,
          itemStyle: { color: palette[name] || "#58a6ff" }
        }))
      }
    ]
  });
}

async function resetDemo() {
  const r = await fetch("/api/reset-demo", { method: "POST" });
  const out = await r.json();
  if (out.ok) {
    msg.success("已恢复初始演示台账");
    emit("reload");
  }
}

function exportReport() {
  const rowsHtml = props.records
    .map(
      (r) =>
        `<tr><td>${r.part_code}</td><td>${r.timestamp}</td><td style="color:${r.status === "OK" ? "#16a34a" : "#dc2626"};font-weight:bold;">${r.status}</td><td>${r.reason}</td><td>${r.area}</td><td>${r.perim}</td><td>${Number(r.circularity).toFixed(3)}</td><td>${r.seg_cnt}</td><td>${Number(r.cycle_ms).toFixed(1)}ms</td></tr>`
    )
    .join("");
  const win = window.open("", "_blank");
  if (!win) {
    msg.warning("请允许弹窗以查看报告");
    return;
  }
  win.document.write(`<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><title>K230D 质检报告</title><style>body{font-family:"Microsoft YaHei",sans-serif;padding:24px;max-width:960px;margin:auto}table{width:100%;border-collapse:collapse;font-size:12px}th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left}th{background:#f1f5f9}@media print{.no-print{display:none}}</style></head><body><button class="no-print" onclick="window.print()" style="float:right;padding:6px 12px">打印 / 导出 PDF</button><h2>正点原子 K230D BOX · 零件几何特征综合质检报告</h2><p>生成时间：${new Date().toLocaleString()} | 累计：${props.records.length} 件 | 良率：${yieldRate.value}% | 平均节拍：${avgCycle.value} ms</p><table><thead><tr><th>件号</th><th>时间</th><th>判定</th><th>原因</th><th>面积</th><th>周长</th><th>圆度</th><th>棱边</th><th>耗时</th></tr></thead><tbody>${rowsHtml}</tbody></table></body></html>`);
  win.document.close();
}

const onResize = () => {
  lineChart?.resize();
  pieChart?.resize();
};

onMounted(() => {
  lineChart = echarts.init(lineChartRef.value);
  pieChart = echarts.init(pieChartRef.value);
  renderCharts();
  window.addEventListener("resize", onResize);
});

watch(() => props.records, renderCharts, { deep: true });

onUnmounted(() => {
  window.removeEventListener("resize", onResize);
  lineChart?.dispose();
  pieChart?.dispose();
});
</script>

<style scoped>
.kpi-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
.kpi-val { font-size: 24px; font-weight: 700; margin-top: 4px; }
.green { color: #3fb950; }
.blue { color: #58a6ff; }
.red { color: #f85149; }
.muted { font-size: 12px; color: #8b93a6; }
.charts-row { display: grid; grid-template-columns: 1.35fr 1fr; gap: 12px; margin-bottom: 12px; }
.chart-box { width: 100%; height: 210px; }
@media (max-width: 1024px) {
  .kpi-row, .charts-row { grid-template-columns: 1fr; }
}
</style>
