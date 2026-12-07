<template>
  <div class="split-bench">
    <!-- 左/主视窗区 -->
    <section class="viewport-pane">
      <div class="pane-toolbar">
        <div class="tb-left">
          <span class="pane-title">光学检测视窗</span>
          <n-button-group size="tiny">
            <n-button :type="viewMode === 'overlay' ? 'primary' : 'default'" @click="setViewMode('overlay')">叠加视窗</n-button>
            <n-button :type="viewMode === 'binary' ? 'primary' : 'default'" @click="setViewMode('binary')">二值掩膜</n-button>
            <n-button :type="viewMode === 'diff' ? 'primary' : 'default'" @click="setViewMode('diff')">模板差分</n-button>
          </n-button-group>
          <span class="tb-sep" />
          <n-space size="small" align="center">
            <n-checkbox v-model:checked="useLightComp" @update:checked="run">光照补偿</n-checkbox>
            <n-checkbox v-model:checked="showEdges" @update:checked="run">Canny</n-checkbox>
            <n-checkbox v-model:checked="showSegs" @update:checked="run">LSD</n-checkbox>
          </n-space>
        </div>
        <div class="tb-right mono">
          <span class="tele-badge">节拍 {{ evalRes.cycle_ms.toFixed(1) }} ms</span>
          <span class="tele-badge">吞吐 {{ evalRes.throughput.toFixed(1) }} 件/s</span>
        </div>
      </div>

      <div class="canvas-stage">
        <canvas
          ref="canvasRef"
          :width="WORK_W"
          :height="WORK_H"
          :class="{ 'drag-mode': dragRoiMode }"
          @mousedown="onMouseDown"
          @mousemove="onMouseMove"
          @mouseleave="cursorPos = null"
        />
        <video ref="videoRef" autoplay playsinline muted style="display:none" />
      </div>

      <div class="telemetry-strip mono">
        <span>RES: 1280×960 HD RGB</span>
        <span>ROI: ({{ roi.x }}, {{ roi.y }}, {{ roi.w }}×{{ roi.h }})</span>
        <span>XY: {{ cursorPos ? `(${cursorPos.x}, ${cursorPos.y})` : "(--, --)" }}</span>
        <span>SCALE: {{ mmPerPx > 0 ? `${mmPerPx.toFixed(3)} mm/px` : "PX ONLY" }}</span>
        <span>COMP: {{ useLightComp ? "ADAPTIVE" : "FIXED-128" }}</span>
      </div>

      <!-- 底部紧凑 2 排硬件控制台 -->
      <div class="bench-controls">
        <div class="ctrl-band between">
          <div class="ctrl-group">
            <span class="ctrl-key">样件</span>
            <n-button-group size="tiny">
              <n-button
                v-for="p in PRESET_SAMPLES"
                :key="p.key"
                :type="!uploadedImage && preset === p.key ? 'primary' : 'default'"
                @click="selectPreset(p.key)"
              >
                {{ p.label }}
              </n-button>
            </n-button-group>
          </div>
          <div class="slider-group">
            <span class="ctrl-key">光照 <b class="mono readout-pill">{{ lightText }}</b></span>
            <n-slider v-model:value="lightBias" :min="-85" :max="85" :step="1" style="width:150px" @update:value="run" />
          </div>
          <span class="muted mono" style="font-size:11.5px">{{ tplStatus }}</span>
        </div>

        <div class="ctrl-band between">
          <div class="ctrl-group">
            <n-button size="tiny" type="primary" @click="calibrateTemplate">标定模板 (K0)</n-button>
            <n-button size="tiny" type="success" @click="archiveCurrent">编号存档 (K1)</n-button>
            <span class="dock-sep" />
            <n-button size="tiny" @click="triggerUpload">导入图片</n-button>
            <input ref="fileInputRef" type="file" accept="image/*" hidden @change="onFileUpload" />
            <n-button size="tiny" @click="toggleWebcam">{{ webcamActive ? "关闭相机" : "摄像头" }}</n-button>
            <n-button size="tiny" :type="dragRoiMode ? 'warning' : 'default'" @click="toggleDragRoi">框选 ROI</n-button>
            <n-button size="tiny" @click="resetRoi">重置</n-button>
          </div>

          <div class="ctrl-group">
            <span class="ctrl-key">比例尺</span>
            <n-input-number v-model:value="refMm" size="tiny" :min="1" :max="500" :step="0.5" style="width:74px" />
            <n-button size="tiny" @click="calibrateScale">标定</n-button>
            <span class="dock-sep" />
            <n-select v-model:value="activeSlot" size="tiny" :options="TEMPLATE_SLOTS" style="width:116px" />
            <n-button size="tiny" @click="saveSlot">存入</n-button>
            <n-button size="tiny" @click="loadSlot">加载</n-button>
            <span class="dock-sep" />
            <n-button size="tiny" :type="voiceAlertEnabled ? 'primary' : 'default'" @click="toggleVoice">
              语音: {{ voiceAlertEnabled ? "开" : "关" }}
            </n-button>
          </div>
        </div>
      </div>
    </section>

    <!-- 右侧属性检查器面板 (Inspector Panel，无嵌套大卡片) -->
    <aside class="inspector-pane">
      <div class="insp-section">
        <div class="verdict-strip" :class="evalRes.status === 'OK' ? 'ok' : 'ng'">
          <div>
            <div class="insp-sub">判定结论</div>
            <div class="verdict-txt mono">{{ evalRes.status }} · {{ evalRes.reason }}</div>
          </div>
          <span class="code-chip mono">{{ lastCode }}</span>
        </div>
      </div>

      <div class="insp-section">
        <div class="insp-header">
          <span>几何量测读数 (F2-1)</span>
          <span class="mono muted">{{ records.length }} 件 · 良率 {{ yieldRate }}%</span>
        </div>
        <div class="prop-table">
          <div class="prop-row" v-for="m in metricRows" :key="m.label">
            <div class="prop-top">
              <span class="prop-name">{{ m.label }}</span>
              <span class="prop-val mono">{{ m.valText }}</span>
            </div>
            <div class="prop-bar-track">
              <div class="prop-bar-fill" :style="{ width: `${m.pct}%`, background: m.color }" />
            </div>
            <div class="prop-sub mono">{{ m.sub }}</div>
          </div>
        </div>
      </div>

      <div class="insp-section">
        <div class="insp-header"><span>缺料定位 (任务 3)</span></div>
        <div class="defect-note" :class="evalRes.defects > 0 ? 'alert' : 'clean'">
          {{ evalRes.defects > 0 ? `检出 ${evalRes.defects} 处缺料/轮廓差异（已红框标定）` : "无局部缺料或轮廓差异" }}
        </div>
      </div>

      <div class="insp-section">
        <div class="insp-header">
          <span>K230D 投屏与遥控</span>
          <span class="mono muted">{{ previewState.running ? "ONLINE" : "OFFLINE" }}</span>
        </div>
        <div class="mirror-box">
          <img v-if="previewState.running && previewState.image_data_url" :src="previewState.image_data_url" alt="K230D 实时投屏" />
          <span v-else class="muted" style="font-size:11px">未联机（点击顶栏「连接 K230D」可同步画面）</span>
        </div>
        <div class="remote-grid">
          <n-button size="tiny" @click="sendRemote('CMD:K0')">标定 K0</n-button>
          <n-button size="tiny" @click="sendRemote('CMD:K1')">抓拍 K1</n-button>
          <n-button size="tiny" @click="sendRemote('CMD:K2')">光照 K2</n-button>
          <n-button size="tiny" :type="autoCount ? 'primary' : 'default'" @click="toggleAutoCount">
            自动计件: {{ autoCount ? "开" : "关" }}
          </n-button>
          <n-button size="tiny" :type="beepEnabled ? 'primary' : 'default'" @click="toggleBeep">
            蜂鸣: {{ beepEnabled ? "开" : "静音" }}
          </n-button>
          <n-button size="tiny" :type="aiEnabled ? 'primary' : 'default'" @click="toggleAi">
            KPU: {{ aiEnabled ? "开" : "关" }}
          </n-button>
        </div>
      </div>

      <div class="insp-section" style="border-bottom:none">
        <div class="insp-header">
          <span>动态公差参数</span>
          <n-button size="tiny" @click="applyTolToBoard">下发板端</n-button>
        </div>
        <div class="tol-grid">
          <div>
            <span class="tol-lbl mono">面积 ±{{ tolAreaPct }}%</span>
            <n-slider v-model:value="tolAreaPct" :min="5" :max="30" @update:value="onTolChange" />
          </div>
          <div>
            <span class="tol-lbl mono">周长 ±{{ tolPerimPct }}%</span>
            <n-slider v-model:value="tolPerimPct" :min="5" :max="35" @update:value="onTolChange" />
          </div>
          <div>
            <span class="tol-lbl mono">圆度 ±{{ (tolCircPct / 100).toFixed(2) }}</span>
            <n-slider v-model:value="tolCircPct" :min="5" :max="35" @update:value="onTolChange" />
          </div>
          <div>
            <span class="tol-lbl mono">缺料阈值 {{ tolDiff }}</span>
            <n-slider v-model:value="tolDiff" :min="30" :max="110" @update:value="onTolChange" />
          </div>
        </div>
      </div>
    </aside>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from "vue";
import { useMessage } from "naive-ui";
import { inspectorApi } from "../api/inspector";
import { PRESET_SAMPLES, TEMPLATE_SLOTS } from "../constants/inspectorConfig";
import { WORK_W, WORK_H, createDefaultRoi, evaluateFrame } from "../utils/visionEngine";

const props = defineProps({
  records: { type: Array, required: true },
  voiceAlertEnabled: { type: Boolean, required: true }
});
const emit = defineEmits(["archived", "update:voiceAlertEnabled", "calibrated"]);

const msg = useMessage();
const canvasRef = ref(null);
const videoRef = ref(null);
const fileInputRef = ref(null);

const srcCanvas = document.createElement("canvas");
srcCanvas.width = WORK_W;
srcCanvas.height = WORK_H;
const srcCtx = srcCanvas.getContext("2d", { willReadFrequently: true });

const preset = ref("ok");
const viewMode = ref("overlay");
const lightBias = ref(0);
const useLightComp = ref(true);
const showEdges = ref(true);
const showSegs = ref(true);
const uploadedImage = ref(null);
const webcamActive = ref(false);
let webcamStream = null;
let animHandle = null;

const roi = reactive(createDefaultRoi());
const tolAreaPct = ref(12);
const tolPerimPct = ref(15);
const tolCircPct = ref(18);
const tolDiff = ref(65);
const tol = reactive({ areaRatio: 0.12, perimRatio: 0.15, circDiff: 0.18, aspectDiff: 0.20, segDiff: 1 });

const templateState = ref(null);
const tplStatus = ref("模板: 默认标准件");
const refMm = ref(50);
const mmPerPx = ref(parseFloat(localStorage.getItem("k230d_mm_per_px") || "0") || 0);
const activeSlot = ref("A");

const dragRoiMode = ref(false);
const cursorPos = ref(null);
let dragStart = null;
let dragCur = null;

const autoCount = ref(false);
const beepEnabled = ref(true);
const aiEnabled = ref(false);
const previewState = reactive({ running: false, image_data_url: "" });
let pvTimer = null;

const evalRes = reactive({
  status: "OK", reason: "PASS", area: 0, perim: 0,
  circularity: 0, aspect: 0, seg_cnt: 0, defects: 0,
  cycle_ms: 0, throughput: 0, mask: null, bboxW: 0
});

const lightText = computed(() =>
  lightBias.value === 0 ? "0%" : (lightBias.value > 0 ? `+${lightBias.value}` : `${lightBias.value}`)
);
const lastCode = computed(() => (props.records.length ? props.records[props.records.length - 1].part_code : "--"));
const yieldRate = computed(() => {
  if (!props.records.length) return "--";
  const ok = props.records.filter((r) => r.status === "OK").length;
  return ((ok * 100) / props.records.length).toFixed(1);
});

function barInfo(diff, maxTol) {
  const pct = Math.min(100, Math.max(6, Math.round((Math.abs(diff) / Math.max(0.001, maxTol)) * 100)));
  const color = Math.abs(diff) > maxTol ? "#da3633" : (pct > 70 ? "#d29922" : "#2ea043");
  return { pct, color };
}

const metricRows = computed(() => {
  const tpl = templateState.value || evalRes;
  const aDiff = (evalRes.area - tpl.area) / Math.max(1, tpl.area);
  const pDiff = (evalRes.perim - tpl.perim) / Math.max(1, tpl.perim);
  const cDiff = evalRes.circularity - tpl.circularity;
  const aspDiff = evalRes.aspect - tpl.aspect;
  const tSeg = templateState.value ? templateState.value.segCnt : evalRes.seg_cnt;
  const sDiff = evalRes.seg_cnt - tSeg;

  const aMm = mmPerPx.value > 0 ? ` (${(evalRes.area * mmPerPx.value * mmPerPx.value).toFixed(1)}mm²)` : "";
  const pMm = mmPerPx.value > 0 ? ` (${(evalRes.perim * mmPerPx.value).toFixed(1)}mm)` : "";

  return [
    { label: "面积", valText: `${evalRes.area}px${aMm}`, sub: `基准 ${tpl.area} · ${(aDiff * 100).toFixed(1)}%`, ...barInfo(aDiff, tol.areaRatio) },
    { label: "周长", valText: `${evalRes.perim}px${pMm}`, sub: `基准 ${tpl.perim} · ${(pDiff * 100).toFixed(1)}%`, ...barInfo(pDiff, tol.perimRatio) },
    { label: "圆度", valText: evalRes.circularity.toFixed(3), sub: `基准 ${tpl.circularity.toFixed(3)} · ${cDiff >= 0 ? "+" : ""}${cDiff.toFixed(3)}`, ...barInfo(cDiff, tol.circDiff) },
    { label: "长宽比", valText: evalRes.aspect.toFixed(2), sub: `基准 ${tpl.aspect.toFixed(2)} · ${aspDiff >= 0 ? "+" : ""}${aspDiff.toFixed(2)}`, ...barInfo(aspDiff, tol.aspectDiff) },
    { label: "LSD 棱边", valText: `${evalRes.seg_cnt} / ${tSeg}`, sub: `差值 ${sDiff >= 0 ? "+" : ""}${sDiff} 条`, ...barInfo(sDiff, tol.segDiff) }
  ];
});

function run() {
  if (!canvasRef.value) return null;
  const outCtx = canvasRef.value.getContext("2d", { willReadFrequently: true });
  const dragBox =
    dragRoiMode.value && dragStart && dragCur
      ? { x: Math.min(dragStart.x, dragCur.x), y: Math.min(dragStart.y, dragCur.y), w: Math.abs(dragCur.x - dragStart.x), h: Math.abs(dragCur.y - dragStart.y) }
      : null;

  const res = evaluateFrame({
    srcCtx, outCtx, roi, tol,
    preset: preset.value, lightBias: lightBias.value,
    useLightComp: useLightComp.value, showEdges: showEdges.value,
    showSegs: showSegs.value, uploadedImage: uploadedImage.value,
    webcamActive: webcamActive.value, videoEl: videoRef.value,
    templateState: templateState.value, dragBox, viewMode: viewMode.value
  });

  Object.assign(evalRes, res);
  if (!templateState.value && res.resolvedTemplate) {
    templateState.value = res.resolvedTemplate;
    emit("calibrated", res.resolvedTemplate);
  }
  return res;
}

function selectPreset(k) { uploadedImage.value = null; preset.value = k; run(); }
function setViewMode(m) { viewMode.value = m; run(); }

function calibrateTemplate() {
  const res = run();
  if (!res || res.area < 800) { msg.error("未检测到有效零件"); return; }
  templateState.value = { mask: new Uint8Array(res.mask), area: res.area, perim: res.perim, circularity: res.circularity, aspect: res.aspect, segCnt: res.seg_cnt };
  emit("calibrated", templateState.value);
  tplStatus.value = `已标定 (${res.area}px/${res.seg_cnt}边)`;
  run();
  msg.success("标准模板标定成功");
}

async function archiveCurrent() {
  run();
  const dataUrl = canvasRef.value.toDataURL("image/jpeg", 0.9);
  const out = await inspectorApi.archiveRecord({
    status: evalRes.status, reason: evalRes.reason, area: evalRes.area,
    perim: evalRes.perim, circularity: evalRes.circularity, aspect: evalRes.aspect,
    seg_cnt: evalRes.seg_cnt, defects: evalRes.defects, cycle_ms: evalRes.cycle_ms,
    image_data_url: dataUrl, source: "sim"
  });
  if (out.ok) {
    msg.success(`已归档 ${out.record.part_code} (${out.record.status})`);
    emit("archived");
  }
}

function triggerUpload() { fileInputRef.value.click(); }
function onFileUpload(e) {
  const file = e.target.files[0];
  if (!file) return;
  const img = new Image();
  img.onload = () => { uploadedImage.value = img; run(); msg.info(`已加载「${file.name}」`); };
  img.src = URL.createObjectURL(file);
}

async function toggleWebcam() {
  if (!webcamActive.value) {
    try {
      webcamStream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 } });
      videoRef.value.srcObject = webcamStream;
      webcamActive.value = true;
      const loop = () => { if (webcamActive.value) { run(); animHandle = requestAnimationFrame(loop); } };
      loop();
    } catch (err) { msg.error("无法打开摄像头: " + err.message); }
  } else {
    webcamActive.value = false;
    cancelAnimationFrame(animHandle);
    if (webcamStream) webcamStream.getTracks().forEach((t) => t.stop());
    run();
  }
}

function calibrateScale() {
  run();
  if (!evalRes.bboxW || !refMm.value || refMm.value <= 0) { msg.error("未检测到有效零件"); return; }
  mmPerPx.value = refMm.value / evalRes.bboxW;
  localStorage.setItem("k230d_mm_per_px", String(mmPerPx.value));
  msg.success(`比例尺: 1 px = ${mmPerPx.value.toFixed(3)} mm`);
}

function toggleDragRoi() { dragRoiMode.value = !dragRoiMode.value; }
async function resetRoi() {
  Object.assign(roi, createDefaultRoi());
  templateState.value = null;
  run();
  await sendRemote("CMD:ROI:24,68,400,344", true);
}

function canvasCoords(e) {
  const rect = canvasRef.value.getBoundingClientRect();
  return { x: Math.round(((e.clientX - rect.left) / rect.width) * WORK_W), y: Math.round(((e.clientY - rect.top) / rect.height) * WORK_H) };
}
function onMouseDown(e) { if (dragRoiMode.value) { dragStart = canvasCoords(e); dragCur = dragStart; } }
function onMouseMove(e) {
  const pt = canvasCoords(e);
  cursorPos.value = pt;
  if (dragRoiMode.value && dragStart) { dragCur = pt; run(); }
}
function onMouseUp() {
  if (!dragRoiMode.value || !dragStart || !dragCur) return;
  const x0 = Math.max(20, Math.min(WORK_W - 140, Math.min(dragStart.x, dragCur.x)));
  const y0 = Math.max(96, Math.min(WORK_H - 140, Math.min(dragStart.y, dragCur.y)));
  const w0 = Math.max(120, Math.min(WORK_W - x0 - 20, Math.abs(dragCur.x - dragStart.x)));
  const h0 = Math.max(120, Math.min(WORK_H - y0 - 20, Math.abs(dragCur.y - dragStart.y)));
  dragStart = null; dragCur = null; dragRoiMode.value = false;
  Object.assign(roi, { x: x0, y: y0, w: w0, h: h0 });
  templateState.value = null;
  run();
  const bx = Math.max(8, Math.min(360, Math.round((x0 / WORK_W) * 440)));
  const by = Math.max(52, Math.min(360, Math.round((y0 / WORK_H) * 480)));
  const bw = Math.max(80, Math.min(436 - bx, Math.round((w0 / WORK_W) * 440)));
  const bh = Math.max(80, Math.min(428 - by, Math.round((h0 / WORK_H) * 480)));
  sendRemote(`CMD:ROI:${bx},${by},${bw},${bh}`, true);
}

function saveSlot() {
  run();
  if (!evalRes.mask || evalRes.area < 500) { msg.error("无有效零件"); return; }
  let store = {};
  try { store = JSON.parse(localStorage.getItem("k230d_tpl_slots") || "{}"); } catch {}
  store[activeSlot.value] = { area: evalRes.area, perim: evalRes.perim, circularity: evalRes.circularity, aspect: evalRes.aspect, segCnt: evalRes.seg_cnt, roi: { ...roi }, mask: Array.from(evalRes.mask), tol: { ...tol } };
  localStorage.setItem("k230d_tpl_slots", JSON.stringify(store));
  templateState.value = { mask: new Uint8Array(evalRes.mask), area: evalRes.area, perim: evalRes.perim, circularity: evalRes.circularity, aspect: evalRes.aspect, segCnt: evalRes.seg_cnt };
  emit("calibrated", templateState.value);
  tplStatus.value = `槽位 ${activeSlot.value} (${evalRes.area}px)`;
  run();
  msg.success(`已存入槽位 ${activeSlot.value}`);
}

function loadSlot() {
  let store = {};
  try { store = JSON.parse(localStorage.getItem("k230d_tpl_slots") || "{}"); } catch {}
  const item = store[activeSlot.value];
  if (item && item.mask) {
    if (item.roi) Object.assign(roi, item.roi);
    templateState.value = { mask: new Uint8Array(item.mask), area: item.area, perim: item.perim, circularity: item.circularity, aspect: item.aspect, segCnt: item.segCnt };
    if (item.tol) Object.assign(tol, item.tol);
    emit("calibrated", templateState.value);
    tplStatus.value = `槽位 ${activeSlot.value} (${item.area}px)`;
    run();
    msg.success(`已加载槽位 ${activeSlot.value}`);
  } else {
    msg.info(`本机槽位 ${activeSlot.value} 为空，已同步板端槽位`);
  }
  sendRemote(`CMD:SLOT:${activeSlot.value}`, true);
}

function toggleVoice() { emit("update:voiceAlertEnabled", !props.voiceAlertEnabled); }

async function sendRemote(cmd, silent = false) {
  try {
    const out = await inspectorApi.sendRemoteCmd(cmd);
    if (!silent) { if (out.ok) msg.success(out.message); else msg.warning(out.message); }
    return out.ok;
  } catch { return false; }
}

async function toggleAutoCount() { const n = !autoCount.value; if (await sendRemote(n ? "CMD:AUTO_ON" : "CMD:AUTO_OFF")) autoCount.value = n; }
async function toggleBeep() { const n = !beepEnabled.value; if (await sendRemote(n ? "CMD:BEEP_ON" : "CMD:BEEP_OFF")) beepEnabled.value = n; }
async function toggleAi() { const n = !aiEnabled.value; if (await sendRemote(n ? "CMD:AI_ON" : "CMD:AI_OFF")) aiEnabled.value = n; }

function onTolChange() {
  tol.areaRatio = tolAreaPct.value / 100.0;
  tol.perimRatio = tolPerimPct.value / 100.0;
  tol.circDiff = tolCircPct.value / 100.0;
  run();
}
function applyTolToBoard() {
  onTolChange();
  sendRemote(`CMD:TOL:${tol.areaRatio.toFixed(2)},${tol.perimRatio.toFixed(2)},${tol.circDiff.toFixed(2)},${tolDiff.value}`);
}

onMounted(() => {
  window.addEventListener("mouseup", onMouseUp);
  run(); run();
  pvTimer = setInterval(async () => {
    try {
      const pv = await inspectorApi.getPreview();
      previewState.running = !!pv.running;
      previewState.image_data_url = pv.image_data_url || "";
    } catch {}
  }, 750);
});

onUnmounted(() => {
  window.removeEventListener("mouseup", onMouseUp);
  if (pvTimer) clearInterval(pvTimer);
  if (webcamStream) webcamStream.getTracks().forEach((t) => t.stop());
});
</script>

<style scoped>
.split-bench {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}

.viewport-pane {
  display: flex;
  flex-direction: column;
  padding: 10px 14px;
  border-right: 1px solid #2b303a;
  background: #121418;
  min-height: 0;
  overflow-y: auto;
}

.pane-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  gap: 8px;
  flex-wrap: wrap;
}

.tb-left, .tb-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.pane-title {
  font-size: 13px;
  font-weight: 600;
  color: #e6eaf2;
}

.tb-sep,
.dock-sep {
  display: inline-block;
  width: 1px;
  height: 16px;
  background: #2f3644;
  margin: 0 2px;
}

.tele-badge {
  font-size: 11.5px;
  color: #a6b0c4;
  background: #0f1217;
  border: 1px solid #2b303a;
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.5);
  padding: 2px 8px;
  border-radius: 3px;
}

.canvas-stage {
  flex: 1;
  min-height: 300px;
  background-color: #06080b;
  background-image:
    linear-gradient(90deg, rgba(148, 163, 184, 0.14) 1px, transparent 1px),
    linear-gradient(180deg, rgba(148, 163, 184, 0.14) 1px, transparent 1px),
    radial-gradient(rgba(43, 125, 233, 0.11) 1px, transparent 1px);
  background-size: 64px 8px, 8px 64px, 24px 24px;
  background-position: top left, top left, center center;
  background-repeat: repeat-x, repeat-y, repeat;
  border: 1px solid #2b303a;
  box-shadow: inset 0 4px 18px rgba(0, 0, 0, 0.85), inset 0 0 0 1px #191e27;
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 10px;
  overflow: hidden;
}

.canvas-stage canvas {
  max-width: 100%;
  max-height: 556px;
  width: auto;
  height: auto;
  aspect-ratio: 4 / 3;
  display: block;
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.65), 0 0 0 1px #323946;
}

.canvas-stage canvas.drag-mode { cursor: crosshair; }

.telemetry-strip {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 5px 10px;
  background: #101318;
  border: 1px solid #2b303a;
  border-top: none;
  font-size: 11.5px;
  color: #9aa4b8;
}

.bench-controls {
  margin-top: 8px;
  background: linear-gradient(180deg, #1c2028 0%, #161920 100%);
  border: 1px solid #2b303a;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ctrl-band {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 7px;
  border-bottom: 1px solid #252a34;
}

.ctrl-band:last-child {
  padding-bottom: 0;
  border-bottom: none;
}

.ctrl-band.between { justify-content: space-between; }
.ctrl-group { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ctrl-key { font-size: 12px; color: #9aa4b8; }
.readout-pill {
  display: inline-block;
  padding: 1px 6px;
  background: #0d1015;
  border: 1px solid #2b303a;
  border-radius: 2px;
  color: #e6edf3;
}
.slider-group { display: flex; align-items: center; gap: 10px; }

/* 右侧属性检查器 */
.inspector-pane {
  background: linear-gradient(180deg, #191d24 0%, #15181e 100%);
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
}

.insp-section {
  padding: 10px 12px;
  border-bottom: 1px solid #2b303a;
}

.insp-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  font-weight: 600;
  color: #a6b0c4;
  margin-bottom: 8px;
  letter-spacing: 0.3px;
}

.verdict-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 10px;
  border: 1px solid #2b303a;
  border-left-width: 4px;
  border-radius: 3px;
}
.verdict-strip.ok { background: rgba(46, 160, 67, 0.11); border-color: #294932; border-left-color: #2ea043; }
.verdict-strip.ng { background: rgba(218, 54, 51, 0.12); border-color: #522a2c; border-left-color: #da3633; }
.insp-sub { font-size: 11.5px; color: #9aa4b8; }
.verdict-txt { font-size: 18px; font-weight: 700; color: #f4f7fc; letter-spacing: 0.2px; }
.code-chip { font-size: 11.5px; background: #121418; border: 1px solid #2b303a; padding: 3px 7px; border-radius: 3px; }

.prop-table { display: flex; flex-direction: column; gap: 6px; }
.prop-row { padding: 4px 0; border-bottom: 1px solid #232730; }
.prop-row:last-child { border-bottom: none; }
.prop-top { display: flex; justify-content: space-between; align-items: baseline; font-size: 12.5px; margin-bottom: 3px; }
.prop-name { color: #c5cde0; font-weight: 500; }
.prop-val { color: #f4f7fc; font-weight: 600; }
.prop-bar-track { height: 3px; background: #101216; overflow: hidden; }
.prop-bar-fill { height: 100%; }
.prop-sub { font-size: 11.5px; color: #8c96ab; margin-top: 2px; }

.defect-note { padding: 6px 8px; font-size: 12px; border-radius: 3px; }
.defect-note.clean { background: rgba(46, 160, 67, 0.08); color: #6ee787; border: 1px solid rgba(46, 160, 67, 0.25); }
.defect-note.alert { background: rgba(218, 54, 51, 0.12); color: #fca5a5; border: 1px solid rgba(218, 54, 51, 0.35); }

.mirror-box { background: #0b0d10; border: 1px solid #2b303a; min-height: 98px; display: flex; align-items: center; justify-content: center; padding: 4px; text-align: center; margin-bottom: 8px; }
.mirror-box img { width: 100%; display: block; }
.remote-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
.tol-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 10px; }
.tol-lbl { font-size: 12px; color: #b8c0d0; }
.muted { color: #8b93a6; }

@media (max-width: 1080px) {
  .split-bench { grid-template-columns: 1fr; }
  .viewport-pane { border-right: none; border-bottom: 1px solid #2b303a; }
}
</style>
