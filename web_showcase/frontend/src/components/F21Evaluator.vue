<template>
  <div>
    <n-card size="small" style="margin-bottom:12px">
      <div class="toolbar">
        <div>
          <div style="font-weight:600;font-size:14px">F2-1 批量样件准确率自动评测（考核指标：一致率 ≥ 95%）</div>
          <div class="muted">支持一键运行 20 件多光照/多缺陷标准评测集，或导入文件名含 ok/ng 的实拍图片集</div>
        </div>
        <n-space size="small">
          <n-button size="small" type="primary" @click="runBuiltin">一键评测 20 件标准+缺陷集</n-button>
          <n-button size="small" @click="triggerFiles">导入带标签图片集 (ok/ng)</n-button>
          <input ref="filesRef" type="file" accept="image/*" multiple hidden @change="onFilesSelected" />
        </n-space>
      </div>
    </n-card>

    <div class="kpi-row">
      <n-card size="small"><div class="muted">评测样本总数</div><div class="kpi-val mono">{{ rows.length }}</div></n-card>
      <n-card size="small">
        <div class="muted">与标准答案一致率</div>
        <div class="kpi-val mono" :class="parseFloat(acc) >= 95 ? 'green' : 'red'">{{ rows.length ? `${acc}%` : "--%" }}</div>
        <div class="muted">{{ passHint }}</div>
      </n-card>
      <n-card size="small">
        <div class="muted">混淆矩阵 (OK→OK / NG→NG)</div>
        <div class="kpi-val mono blue">{{ tp }} / {{ tn }}</div>
        <div class="muted">误检(FP): {{ fp }} · 漏检(FN): {{ fn }}</div>
      </n-card>
      <n-card size="small">
        <div class="muted">平均单件评测耗时</div>
        <div class="kpi-val mono">{{ avgMs }} ms</div>
      </n-card>
    </div>

    <n-card size="small" title="逐件评测明细（预期标签 vs 算法判定）">
      <n-data-table size="small" :columns="columns" :data="rows" :pagination="{ pageSize: 20 }" />
    </n-card>
  </div>
</template>

<script setup>
import { ref, computed, h } from "vue";
import { NTag, useMessage } from "naive-ui";
import { WORK_W, WORK_H, createDefaultRoi, evaluateFrame } from "../utils/visionEngine";

const props = defineProps({
  templateState: { type: Object, default: null },
  tol: { type: Object, required: true }
});

const msg = useMessage();
const filesRef = ref(null);
const rows = ref([]);

const srcCanvas = document.createElement("canvas");
srcCanvas.width = WORK_W;
srcCanvas.height = WORK_H;
const srcCtx = srcCanvas.getContext("2d", { willReadFrequently: true });

const tp = computed(() => rows.value.filter((r) => r.expected === "OK" && r.actual === "OK").length);
const tn = computed(() => rows.value.filter((r) => r.expected === "NG" && r.actual === "NG").length);
const fp = computed(() => rows.value.filter((r) => r.expected === "OK" && r.actual === "NG").length);
const fn = computed(() => rows.value.filter((r) => r.expected === "NG" && r.actual === "OK").length);
const acc = computed(() => {
  if (!rows.value.length) return "0.0";
  const m = rows.value.filter((r) => r.match).length;
  return ((m * 100) / rows.value.length).toFixed(1);
});
const avgMs = computed(() =>
  rows.value.length ? (rows.value.reduce((s, r) => s + r.ms, 0) / rows.value.length).toFixed(1) : "--"
);
const passHint = computed(() => {
  if (!rows.value.length) return "等待运行评测（目标 ≥ 95%）";
  return parseFloat(acc.value) >= 95 ? "已达标（满足 F2-1 ≥ 95% 指标）" : "未达 95%，可微调公差或光照补偿";
});

const columns = [
  { title: "#", key: "idx", width: 55 },
  { title: "样件名称", key: "name" },
  { title: "光照条件", key: "light", width: 95 },
  {
    title: "标准答案",
    key: "expected",
    width: 90,
    render: (r) => h(NTag, { size: "small", type: r.expected === "OK" ? "success" : "error" }, { default: () => r.expected })
  },
  {
    title: "算法判定",
    key: "actual",
    width: 90,
    render: (r) => h(NTag, { size: "small", type: r.actual === "OK" ? "success" : "error" }, { default: () => r.actual })
  },
  { title: "判定原因", key: "reason", width: 115 },
  { title: "面积", key: "area", width: 85 },
  { title: "圆度", key: "circ", width: 80, render: (r) => r.circ.toFixed(3) },
  {
    title: "一致",
    key: "match",
    width: 75,
    render: (r) => h("span", { style: { color: r.match ? "#3fb950" : "#f85149", fontWeight: 700 } }, r.match ? "一致" : "偏差")
  }
];

function runBuiltin() {
  const roi = createDefaultRoi();
  const baseRes = evaluateFrame({
    srcCtx, outCtx: null, roi, tol: props.tol,
    preset: "ok", lightBias: 0, useLightComp: true,
    showEdges: false, showSegs: false, uploadedImage: null,
    webcamActive: false, videoEl: null, templateState: null, dragBox: null
  });
  const tpl = baseRes.resolvedTemplate;

  const suite = [
    { name: "标准件-正常光", preset: "ok", light: 0, exp: "OK" },
    { name: "标准件-弱光-35", preset: "ok", light: -35, exp: "OK" },
    { name: "标准件-弱光-60", preset: "ok", light: -60, exp: "OK" },
    { name: "标准件-强光+35", preset: "ok", light: 35, exp: "OK" },
    { name: "标准件-强光+60", preset: "ok", light: 60, exp: "OK" },
    { name: "标准件-微暗-20", preset: "ok", light: -20, exp: "OK" },
    { name: "标准件-微亮+20", preset: "ok", light: 20, exp: "OK" },
    { name: "标准件-极弱-75", preset: "ok", light: -75, exp: "OK" },
    { name: "标准件-极亮+75", preset: "ok", light: 75, exp: "OK" },
    { name: "标准件-复测", preset: "ok", light: 10, exp: "OK" },
    { name: "缺角件-正常光", preset: "missing", light: 0, exp: "NG" },
    { name: "缺角件-弱光-45", preset: "missing", light: -45, exp: "NG" },
    { name: "缺角件-强光+45", preset: "missing", light: 45, exp: "NG" },
    { name: "断边件-正常光", preset: "broken_edge", light: 0, exp: "NG" },
    { name: "断边件-弱光-40", preset: "broken_edge", light: -40, exp: "NG" },
    { name: "断边件-强光+40", preset: "broken_edge", light: 40, exp: "NG" },
    { name: "超差件-正常光", preset: "oversize", light: 0, exp: "NG" },
    { name: "超差件-弱光-50", preset: "oversize", light: -50, exp: "NG" },
    { name: "变形件-正常光", preset: "skew", light: 0, exp: "NG" },
    { name: "变形件-强光+50", preset: "skew", light: 50, exp: "NG" }
  ];

  rows.value = suite.map((tc, i) => {
    const res = evaluateFrame({
      srcCtx, outCtx: null, roi, tol: props.tol,
      preset: tc.preset, lightBias: tc.light, useLightComp: true,
      showEdges: false, showSegs: false, uploadedImage: null,
      webcamActive: false, videoEl: null, templateState: tpl, dragBox: null
    });
    return {
      idx: i + 1,
      name: tc.name,
      light: tc.light === 0 ? "正常" : (tc.light > 0 ? `+${tc.light}` : `${tc.light}`),
      expected: tc.exp,
      actual: res.status,
      reason: res.reason,
      area: res.area,
      circ: res.circularity,
      ms: res.cycle_ms,
      match: res.status === tc.exp
    };
  });
  msg.success("已完成 20 件标准+缺陷集批量评测");
}

function triggerFiles() {
  filesRef.value.click();
}

async function onFilesSelected(e) {
  const files = Array.from(e.target.files || []);
  if (!files.length) return;
  const roi = createDefaultRoi();
  const list = [];
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    const baseName = f.name.toLowerCase().replace(/\.[^.]+$/, "");
    const exp = /(^|[^a-z])(ng|fail|defect)([^a-z]|$)/.test(baseName) ? "NG" : "OK";
    await new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        const res = evaluateFrame({
          srcCtx, outCtx: null, roi, tol: props.tol,
          preset: "ok", lightBias: 0, useLightComp: true,
          showEdges: false, showSegs: false, uploadedImage: img,
          webcamActive: false, videoEl: null, templateState: props.templateState, dragBox: null
        });
        list.push({
          idx: i + 1,
          name: f.name,
          light: "实拍图",
          expected: exp,
          actual: res.status,
          reason: res.reason,
          area: res.area,
          circ: res.circularity,
          ms: res.cycle_ms,
          match: res.status === exp
        });
        resolve();
      };
      img.src = URL.createObjectURL(f);
    });
  }
  rows.value = list;
  msg.success(`已完成 ${list.length} 张实拍图片批量评测`);
}
</script>

<style scoped>
.toolbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
.kpi-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
.kpi-val { font-size: 24px; font-weight: 700; margin-top: 4px; }
.green { color: #3fb950; }
.blue { color: #58a6ff; }
.red { color: #f85149; }
.muted { font-size: 12px; color: #8b93a6; }
@media (max-width: 1024px) {
  .kpi-row { grid-template-columns: 1fr; }
}
</style>
