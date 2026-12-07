<template>
  <div class="live-grid">
    <!-- 左侧检测视窗与控制条 -->
    <n-card size="small" :bordered="true">
      <template #header>
        <div class="card-head">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
            <span>检测视窗 (640×480)</span>
            <n-button-group size="tiny">
              <n-button :type="viewMode === 'overlay' ? 'primary' : 'default'" @click="setViewMode('overlay')">叠加视窗</n-button>
              <n-button :type="viewMode === 'binary' ? 'primary' : 'default'" @click="setViewMode('binary')">二值掩膜</n-button>
              <n-button :type="viewMode === 'diff' ? 'primary' : 'default'" @click="setViewMode('diff')">模板差分</n-button>
            </n-button-group>
          </div>
          <n-space size="small">
            <n-tag size="small" class="mono">节拍: {{ evalRes.cycle_ms.toFixed(1) }} ms</n-tag>
            <n-tag size="small" class="mono">吞吐: {{ evalRes.throughput.toFixed(1) }} 件/s</n-tag>
          </n-space>
        </div>
      </template>

      <div class="canvas-wrap">
        <canvas
          ref="canvasRef"
          :width="WORK_W"
          :height="WORK_H"
          :class="{ 'drag-mode': dragRoiMode }"
          @mousedown="onMouseDown"
          @mousemove="onMouseMove"
        />
        <video ref="videoRef" autoplay playsinline muted style="display:none" />
      </div>
      <!-- 工业相机遥测状态条 -->
      <div class="telemetry-strip mono">
        <span>RES: 640×480 RGB</span>
        <span>ROI: ({{ roi.x }}, {{ roi.y }}, {{ roi.w }}×{{ roi.h }})</span>
        <span>SCALE: {{ mmPerPx > 0 ? `${mmPerPx.toFixed(3)} mm/px` : "PX ONLY" }}</span>
        <span>COMP: {{ useLightComp ? "ADAPTIVE" : "FIXED-128" }}</span>
      </div>

      <div class="controls-panel">
        <div class="ctrl-row">
          <span class="ctrl-label">样件场景：</span>
          <n-space size="small" wrap>
            <n-button
              v-for="p in presets"
              :key="p.key"
              size="tiny"
              :type="!uploadedImage && preset === p.key ? 'primary' : 'default'"
              @click="selectPreset(p.key)"
            >
              {{ p.label }}
            </n-button>
          </n-space>
        </div>

        <div class="ctrl-row between">
          <div class="slider-wrap">
            <span class="ctrl-label">环境光照 (F2-2)：<b class="mono">{{ lightText }}</b></span>
            <n-slider v-model:value="lightBias" :min="-85" :max="85" :step="1" style="width:200px" @update:value="run" />
          </div>
          <n-space size="medium" wrap>
            <n-checkbox v-model:checked="useLightComp" @update:checked="run">自适应光照补偿 (KEY2)</n-checkbox>
            <n-checkbox v-model:checked="showEdges" @update:checked="run">Canny 轮廓</n-checkbox>
            <n-checkbox v-model:checked="showSegs" @update:checked="run">LSD 棱边</n-checkbox>
          </n-space>
        </div>

        <n-divider style="margin: 6px 0" />

        <div class="ctrl-row between">
          <n-space size="small" wrap>
            <n-button size="small" type="primary" @click="calibrateTemplate">标定为标准模板 (KEY0)</n-button>
            <n-button size="small" type="success" @click="archiveCurrent">质检编号并存档 (KEY1)</n-button>
            <n-button size="small" @click="triggerUpload">导入本地零件图</n-button>
            <input ref="fileInputRef" type="file" accept="image/*" hidden @change="onFileUpload" />
            <n-button size="small" @click="toggleWebcam">{{ webcamActive ? "关闭摄像头" : "开启电脑摄像头" }}</n-button>
            <n-button size="small" :type="dragRoiMode ? 'warning' : 'default'" @click="toggleDragRoi">拖拽框选 ROI</n-button>
            <n-button size="small" @click="resetRoi">重置 ROI</n-button>
          </n-space>
          <span class="muted">{{ tplStatus }}</span>
        </div>

        <div class="ctrl-row between" style="padding-top:4px;border-top:1px solid #303542">
          <n-space size="small" align="center">
            <span class="ctrl-label">物理标定 (mm):</span>
            <n-input-number v-model:value="refMm" size="tiny" :min="1" :max="500" :step="0.5" style="width:92px" />
            <n-button size="tiny" @click="calibrateScale">标定比例尺</n-button>
            <span class="muted mono">{{ mmPerPx > 0 ? `${mmPerPx.toFixed(3)} mm/px` : "未标定(仅px)" }}</span>
          </n-space>
          <n-space size="small" align="center">
            <span class="ctrl-label">模板库:</span>
            <n-select v-model:value="activeSlot" size="tiny" :options="slotOptions" style="width:130px" />
            <n-button size="tiny" @click="saveSlot">存入槽位</n-button>
            <n-button size="tiny" @click="loadSlot">切换加载</n-button>
          </n-space>
          <n-button size="tiny" :type="voiceAlertEnabled ? 'primary' : 'default'" @click="toggleVoice">
            语音预警: {{ voiceAlertEnabled ? "开" : "关" }}
          </n-button>
        </div>
      </div>
    </n-card>

    <!-- 右侧量化读数与 K230D 投屏遥控 -->
    <n-card size="small" :bordered="true">
      <div class="verdict-banner" :class="evalRes.status === 'OK' ? 'ok' : 'ng'">
        <div>
          <div class="muted" style="font-size:11px">综合判定结论</div>
          <div class="verdict-main mono">{{ evalRes.status }} · {{ evalRes.reason }}</div>
        </div>
        <n-tag size="small" class="mono">最新号: {{ lastCode }}</n-tag>
      </div>

      <div class="section-title">几何特征量化指标 (F2-1)</div>
      <div class="metric-row" v-for="m in metricRows" :key="m.label">
        <div class="metric-head">
          <span class="metric-name">{{ m.label }}</span>
          <strong class="mono metric-val">{{ m.valText }}</strong>
        </div>
        <n-progress
          type="line"
          :percentage="m.pct"
          :show-indicator="false"
          :height="4"
          :color="m.color"
          rail-color="#121418"
        />
        <div class="muted mono metric-sub">{{ m.sub }}</div>
      </div>

      <div class="section-title" style="margin-top:10px">缺料与缺陷定位 (任务 3)</div>
      <div class="defect-banner" :class="evalRes.defects > 0 ? 'alert' : 'clean'">
        {{ evalRes.defects > 0 ? `检测到 ${evalRes.defects} 处缺料/轮廓差异区域（已用红框标定）` : "未发现局部缺料或轮廓差异" }}
      </div>

      <div class="mini-kpis">
        <div class="mini-kpi">
          <span class="muted">累计存档</span>
          <strong class="mono">{{ records.length }}</strong>
        </div>
        <div class="mini-kpi">
          <span class="muted">产线良率</span>
          <strong class="mono">{{ yieldRate }}%</strong>
        </div>
      </div>

      <!-- K230D BOX 实时投屏与远程遥控 -->
      <div class="mirror-panel">
        <div class="card-head" style="margin-bottom:6px">
          <span style="font-weight:600">K230D 实时投屏 & 远程遥控</span>
          <span class="muted">{{ previewState.running ? (previewState.image_data_url ? "投屏中" : "已联机") : "未联机" }}</span>
        </div>
        <div class="mirror-frame">
          <img v-if="previewState.running && previewState.image_data_url" :src="previewState.image_data_url" alt="K230D 实时投屏" />
          <span v-else class="muted">点击顶部「连接 K230D 实时回传本机」后可同步观看板端画面</span>
        </div>
        <div class="remote-grid">
          <n-button size="tiny" @click="sendRemote('CMD:K0')">远程标定 K0</n-button>
          <n-button size="tiny" @click="sendRemote('CMD:K1')">远程抓拍 K1</n-button>
          <n-button size="tiny" @click="sendRemote('CMD:K2')">切换光照 K2</n-button>
          <n-button size="tiny" :type="autoCount ? 'primary' : 'default'" @click="toggleAutoCount">
            自动计件: {{ autoCount ? "开" : "关" }}
          </n-button>
          <n-button size="tiny" :type="beepEnabled ? 'primary' : 'default'" @click="toggleBeep">
            蜂鸣报警: {{ beepEnabled ? "开" : "静音" }}
          </n-button>
          <n-button size="tiny" :type="aiEnabled ? 'primary' : 'default'" @click="toggleAi">
            KPU 双模: {{ aiEnabled ? "开" : "关" }}
          </n-button>
        </div>

        <n-divider style="margin:6px 0" />
        <div class="card-head" style="margin-bottom:4px">
          <span class="muted" style="font-size:11px">公差动态调节（实时下发 K230D）</span>
          <n-button size="tiny" @click="applyTolToBoard">下发到板子</n-button>
        </div>
        <div class="tol-grid">
          <div>
            <span class="tol-lbl">面积 ±{{ tolAreaPct }}%</span>
            <n-slider v-model:value="tolAreaPct" :min="5" :max="30" @update:value="onTolChange" />
          </div>
          <div>
            <span class="tol-lbl">周长 ±{{ tolPerimPct }}%</span>
            <n-slider v-model:value="tolPerimPct" :min="5" :max="35" @update:value="onTolChange" />
          </div>
          <div>
            <span class="tol-lbl">圆度 ±{{ (tolCircPct / 100).toFixed(2) }}</span>
            <n-slider v-model:value="tolCircPct" :min="5" :max="35" @update:value="onTolChange" />
          </div>
          <div>
            <span class="tol-lbl">缺料阈值 {{ tolDiff }}</span>
            <n-slider v-model:value="tolDiff" :min="30" :max="110" @update:value="onTolChange" />
          </div>
        </div>
      </div>
    </n-card>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted } from "vue";
import { useMessage } from "naive-ui";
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

const presets = [
  { key: "ok", label: "标准合格件" },
  { key: "missing", label: "缺料/缺角件" },
  { key: "broken_edge", label: "断边/缺边件" },
  { key: "oversize", label: "尺寸超差件" },
  { key: "skew", label: "变形/圆度异常" }
];
const slotOptions = [
  { label: "槽位 A · 钣金件", value: "A" },
  { label: "槽位 B · 轴类件", value: "B" },
  { label: "槽位 C · 型材件", value: "C" }
];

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
const tplStatus = ref("模板状态：已加载默认标准件");
const refMm = ref(50);
const mmPerPx = ref(parseFloat(localStorage.getItem("k230d_mm_per_px") || "0") || 0);
const activeSlot = ref("A");

const dragRoiMode = ref(false);
let dragStart = null;
let dragCur = null;

const autoCount = ref(false);
const beepEnabled = ref(true);
const aiEnabled = ref(false);
const previewState = reactive({ running: false, image_data_url: "" });
let pvTimer = null;

const evalRes = reactive({
  status: "OK",
  reason: "PASS",
  area: 0,
  perim: 0,
  circularity: 0,
  aspect: 0,
  seg_cnt: 0,
  defects: 0,
  cycle_ms: 0,
  throughput: 0,
  mask: null,
  bboxW: 0
});

const lightText = computed(() =>
  lightBias.value === 0 ? "正常 (0%)" : (lightBias.value > 0 ? `强光 (+${lightBias.value})` : `弱光 (${lightBias.value})`)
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

  const aMm = mmPerPx.value > 0 ? ` (${(evalRes.area * mmPerPx.value * mmPerPx.value).toFixed(1)} mm²)` : "";
  const pMm = mmPerPx.value > 0 ? ` (${(evalRes.perim * mmPerPx.value).toFixed(1)} mm)` : "";

  return [
    {
      label: "轮廓面积 (Area)",
      valText: `${evalRes.area} px${aMm}`,
      sub: `模板 ${tpl.area} px · 偏差 ${(aDiff * 100).toFixed(1)}% (±${tolAreaPct.value}%)`,
      ...barInfo(aDiff, tol.areaRatio)
    },
    {
      label: "轮廓周长 (Perimeter)",
      valText: `${evalRes.perim} px${pMm}`,
      sub: `模板 ${tpl.perim} px · 偏差 ${(pDiff * 100).toFixed(1)}% (±${tolPerimPct.value}%)`,
      ...barInfo(pDiff, tol.perimRatio)
    },
    {
      label: "圆度 (Circularity)",
      valText: evalRes.circularity.toFixed(3),
      sub: `模板 ${tpl.circularity.toFixed(3)} · 偏差 ${cDiff >= 0 ? "+" : ""}${cDiff.toFixed(3)}`,
      ...barInfo(cDiff, tol.circDiff)
    },
    {
      label: "长宽比 (Aspect Ratio)",
      valText: evalRes.aspect.toFixed(2),
      sub: `模板 ${tpl.aspect.toFixed(2)} · 偏差 ${aspDiff >= 0 ? "+" : ""}${aspDiff.toFixed(2)}`,
      ...barInfo(aspDiff, tol.aspectDiff)
    },
    {
      label: "直线棱边数 (LSD)",
      valText: `${evalRes.seg_cnt} / 标 ${tSeg}`,
      sub: `棱边差 ${sDiff >= 0 ? "+" : ""}${sDiff} 条`,
      ...barInfo(sDiff, tol.segDiff)
    }
  ];
});

function run() {
  if (!canvasRef.value) return null;
  const outCtx = canvasRef.value.getContext("2d", { willReadFrequently: true });
  const dragBox =
    dragRoiMode.value && dragStart && dragCur
      ? {
          x: Math.min(dragStart.x, dragCur.x),
          y: Math.min(dragStart.y, dragCur.y),
          w: Math.abs(dragCur.x - dragStart.x),
          h: Math.abs(dragCur.y - dragStart.y)
        }
      : null;

  const res = evaluateFrame({
    srcCtx,
    outCtx,
    roi,
    tol,
    preset: preset.value,
    lightBias: lightBias.value,
    useLightComp: useLightComp.value,
    showEdges: showEdges.value,
    showSegs: showSegs.value,
    uploadedImage: uploadedImage.value,
    webcamActive: webcamActive.value,
    videoEl: videoRef.value,
    templateState: templateState.value,
    dragBox,
    viewMode: viewMode.value
  });

  Object.assign(evalRes, res);
  if (!templateState.value && res.resolvedTemplate) {
    templateState.value = res.resolvedTemplate;
    emit("calibrated", res.resolvedTemplate);
  }
  return res;
}

function selectPreset(k) {
  uploadedImage.value = null;
  preset.value = k;
  run();
}

function setViewMode(mode) {
  viewMode.value = mode;
  run();
}

function calibrateTemplate() {
  const res = run();
  if (!res || res.area < 800) {
    msg.error("未检测到有效零件，无法标定标准模板");
    return;
  }
  templateState.value = {
    mask: new Uint8Array(res.mask),
    area: res.area,
    perim: res.perim,
    circularity: res.circularity,
    aspect: res.aspect,
    segCnt: res.seg_cnt
  };
  emit("calibrated", templateState.value);
  tplStatus.value = `已标定 (${res.area}px / ${res.seg_cnt}边)`;
  run();
  msg.success("标准模板标定成功");
}

async function archiveCurrent() {
  run();
  const dataUrl = canvasRef.value.toDataURL("image/jpeg", 0.9);
  const res = await fetch("/api/archive", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      status: evalRes.status,
      reason: evalRes.reason,
      area: evalRes.area,
      perim: evalRes.perim,
      circularity: evalRes.circularity,
      aspect: evalRes.aspect,
      seg_cnt: evalRes.seg_cnt,
      defects: evalRes.defects,
      cycle_ms: evalRes.cycle_ms,
      image_data_url: dataUrl,
      source: "sim"
    })
  });
  const out = await res.json();
  if (out.ok) {
    msg.success(`已归档 ${out.record.part_code} (${out.record.status})`);
    emit("archived");
  }
}

function triggerUpload() {
  fileInputRef.value.click();
}

function onFileUpload(e) {
  const file = e.target.files[0];
  if (!file) return;
  const img = new Image();
  img.onload = () => {
    uploadedImage.value = img;
    run();
    msg.info(`已加载「${file.name}」，可点击「标定为标准模板」`);
  };
  img.src = URL.createObjectURL(file);
}

async function toggleWebcam() {
  if (!webcamActive.value) {
    try {
      webcamStream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 } });
      videoRef.value.srcObject = webcamStream;
      webcamActive.value = true;
      const loop = () => {
        if (!webcamActive.value) return;
        run();
        animHandle = requestAnimationFrame(loop);
      };
      loop();
    } catch (err) {
      msg.error("无法打开摄像头: " + err.message);
    }
  } else {
    webcamActive.value = false;
    cancelAnimationFrame(animHandle);
    if (webcamStream) webcamStream.getTracks().forEach((t) => t.stop());
    run();
  }
}

function calibrateScale() {
  run();
  if (!evalRes.bboxW || !refMm.value || refMm.value <= 0) {
    msg.error("未检测到有效零件或参考尺寸无效");
    return;
  }
  mmPerPx.value = refMm.value / evalRes.bboxW;
  localStorage.setItem("k230d_mm_per_px", String(mmPerPx.value));
  msg.success(`比例尺标定完成：1 px = ${mmPerPx.value.toFixed(3)} mm`);
}

function toggleDragRoi() {
  dragRoiMode.value = !dragRoiMode.value;
  if (dragRoiMode.value) msg.info("请在检测视窗内按住左键拖拽框选新 ROI");
}

async function resetRoi() {
  Object.assign(roi, createDefaultRoi());
  templateState.value = null;
  run();
  await sendRemote("CMD:ROI:24,68,400,344", true);
  msg.info("已重置默认 ROI");
}

function canvasCoords(e) {
  const rect = canvasRef.value.getBoundingClientRect();
  return {
    x: Math.round(((e.clientX - rect.left) / rect.width) * WORK_W),
    y: Math.round(((e.clientY - rect.top) / rect.height) * WORK_H)
  };
}
function onMouseDown(e) {
  if (!dragRoiMode.value) return;
  dragStart = canvasCoords(e);
  dragCur = dragStart;
}
function onMouseMove(e) {
  if (!dragRoiMode.value || !dragStart) return;
  dragCur = canvasCoords(e);
  run();
}
function onMouseUp() {
  if (!dragRoiMode.value || !dragStart || !dragCur) return;
  const x0 = Math.max(10, Math.min(WORK_W - 70, Math.min(dragStart.x, dragCur.x)));
  const y0 = Math.max(48, Math.min(WORK_H - 70, Math.min(dragStart.y, dragCur.y)));
  const w0 = Math.max(60, Math.min(WORK_W - x0 - 10, Math.abs(dragCur.x - dragStart.x)));
  const h0 = Math.max(60, Math.min(WORK_H - y0 - 10, Math.abs(dragCur.y - dragStart.y)));
  dragStart = null;
  dragCur = null;
  dragRoiMode.value = false;
  Object.assign(roi, { x: x0, y: y0, w: w0, h: h0 });
  templateState.value = null;
  run();
  const bx = Math.max(8, Math.min(360, Math.round((x0 / WORK_W) * 440)));
  const by = Math.max(52, Math.min(360, y0));
  const bw = Math.max(80, Math.min(436 - bx, Math.round((w0 / WORK_W) * 440)));
  const bh = Math.max(80, Math.min(428 - by, h0));
  sendRemote(`CMD:ROI:${bx},${by},${bw},${bh}`, true);
  msg.success(`已更新 ROI: (${x0}, ${y0}, ${w0}×${h0})`);
}

function saveSlot() {
  run();
  if (!evalRes.mask || evalRes.area < 500) {
    msg.error("当前无有效零件");
    return;
  }
  let store = {};
  try { store = JSON.parse(localStorage.getItem("k230d_tpl_slots") || "{}"); } catch {}
  store[activeSlot.value] = {
    area: evalRes.area,
    perim: evalRes.perim,
    circularity: evalRes.circularity,
    aspect: evalRes.aspect,
    segCnt: evalRes.seg_cnt,
    roi: { ...roi },
    mask: Array.from(evalRes.mask),
    tol: { ...tol }
  };
  localStorage.setItem("k230d_tpl_slots", JSON.stringify(store));
  templateState.value = {
    mask: new Uint8Array(evalRes.mask),
    area: evalRes.area,
    perim: evalRes.perim,
    circularity: evalRes.circularity,
    aspect: evalRes.aspect,
    segCnt: evalRes.seg_cnt
  };
  emit("calibrated", templateState.value);
  tplStatus.value = `已存入槽位 ${activeSlot.value} (${evalRes.area}px)`;
  run();
  msg.success(`已存入模板槽位 ${activeSlot.value}`);
}

function loadSlot() {
  let store = {};
  try { store = JSON.parse(localStorage.getItem("k230d_tpl_slots") || "{}"); } catch {}
  const item = store[activeSlot.value];
  if (item && item.mask) {
    if (item.roi) Object.assign(roi, item.roi);
    templateState.value = {
      mask: new Uint8Array(item.mask),
      area: item.area,
      perim: item.perim,
      circularity: item.circularity,
      aspect: item.aspect,
      segCnt: item.segCnt
    };
    if (item.tol) Object.assign(tol, item.tol);
    emit("calibrated", templateState.value);
    tplStatus.value = `当前: 槽位 ${activeSlot.value} (${item.area}px)`;
    run();
    msg.success(`已加载槽位 ${activeSlot.value}`);
  } else {
    msg.info(`本机槽位 ${activeSlot.value} 暂无记录，已尝试同步板端槽位`);
  }
  sendRemote(`CMD:SLOT:${activeSlot.value}`, true);
}

function toggleVoice() {
  emit("update:voiceAlertEnabled", !props.voiceAlertEnabled);
}

async function sendRemote(cmd, silent = false) {
  try {
    const res = await fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd })
    });
    const out = await res.json();
    if (!silent) {
      if (out.ok) msg.success(out.message);
      else msg.warning(out.message);
    }
    return out.ok;
  } catch {
    return false;
  }
}

async function toggleAutoCount() {
  const next = !autoCount.value;
  if (await sendRemote(next ? "CMD:AUTO_ON" : "CMD:AUTO_OFF")) autoCount.value = next;
}
async function toggleBeep() {
  const next = !beepEnabled.value;
  if (await sendRemote(next ? "CMD:BEEP_ON" : "CMD:BEEP_OFF")) beepEnabled.value = next;
}
async function toggleAi() {
  const next = !aiEnabled.value;
  if (await sendRemote(next ? "CMD:AI_ON" : "CMD:AI_OFF")) aiEnabled.value = next;
}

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
  run();
  run();
  pvTimer = setInterval(async () => {
    try {
      const r = await fetch("/api/preview");
      const pv = await r.json();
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

defineExpose({ getTemplate: () => templateState.value, getTol: () => ({ ...tol }) });
</script>

<style scoped>
.live-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.58fr) minmax(330px, 0.92fr);
  gap: 12px;
  align-items: start;
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.canvas-wrap {
  background: #0d0f12;
  border: 1px solid #303542;
  border-radius: 4px;
  overflow: hidden;
  display: flex;
  justify-content: center;
}
.canvas-wrap canvas {
  width: 100%;
  max-width: 680px;
  height: auto;
  display: block;
}
.canvas-wrap canvas.drag-mode { cursor: crosshair; }
.controls-panel {
  margin-top: 10px;
  background: #14161a;
  border: 1px solid #2a2f3a;
  border-radius: 4px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.telemetry-strip {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 5px 10px;
  background: #121418;
  border: 1px solid #2a2f3a;
  border-top: none;
  border-radius: 0 0 4px 4px;
  font-size: 11px;
  color: #7c8599;
}
.ctrl-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.ctrl-row.between { justify-content: space-between; }
.ctrl-label { font-size: 12px; color: #8b93a6; }
.slider-wrap { display: flex; align-items: center; gap: 10px; }
.muted { font-size: 12px; color: #8b93a6; }
.verdict-banner {
  border-radius: 4px;
  padding: 10px 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border: 1px solid #2a2f3a;
  border-left-width: 4px;
  margin-bottom: 12px;
}
.verdict-banner.ok { background: rgba(46, 160, 67, 0.11); border-color: #2a4a33; border-left-color: #2ea043; }
.verdict-banner.ng { background: rgba(218, 54, 51, 0.12); border-color: #532b2d; border-left-color: #da3633; }
.verdict-main { font-size: 19px; font-weight: 700; letter-spacing: 0.3px; }
.section-title { font-size: 11px; color: #7c8599; font-weight: 600; letter-spacing: 0.6px; margin-bottom: 7px; padding-bottom: 4px; border-bottom: 1px solid #252932; }
.metric-row { margin-bottom: 8px; padding: 5px 8px; background: #14161a; border: 1px solid #242832; border-radius: 3px; }
.metric-head { display: flex; justify-content: space-between; align-items: baseline; font-size: 12px; margin-bottom: 4px; }
.metric-name { color: #b8c0d0; }
.metric-val { color: #f0f4fa; font-size: 12.5px; }
.metric-sub { font-size: 10.5px; margin-top: 3px; color: #6e778b; }
.defect-banner { padding: 8px 10px; border-radius: 4px; font-size: 12px; margin-bottom: 10px; }
.defect-banner.clean { background: rgba(46, 160, 67, 0.08); color: #6ee787; border: 1px solid rgba(46, 160, 67, 0.3); }
.defect-banner.alert { background: rgba(218, 54, 51, 0.12); color: #fca5a5; border: 1px solid rgba(218, 54, 51, 0.4); }
.mini-kpis { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
.mini-kpi { background: #14161a; border: 1px solid #2a2f3a; border-radius: 4px; padding: 8px 10px; display: flex; flex-direction: column; }
.mini-kpi strong { font-size: 17px; margin-top: 2px; color: #f0f4fa; }
.mirror-panel { background: #14161a; border: 1px solid #2a2f3a; border-radius: 4px; padding: 10px; }
.mirror-frame { background: #0d0f12; border: 1px solid #303542; border-radius: 4px; min-height: 112px; display: flex; align-items: center; justify-content: center; padding: 6px; text-align: center; margin-bottom: 8px; }
.mirror-frame img { width: 100%; border-radius: 2px; display: block; }
.remote-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.tol-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 10px; }
.tol-lbl { font-size: 11px; color: #e2e6ee; }
@media (max-width: 1024px) {
  .live-grid { grid-template-columns: 1fr; }
}
</style>
