<template>
  <div class="split-bench">
    <!-- 左/主视窗区 -->
    <section class="viewport-pane">
      <div class="pane-toolbar">
        <div class="tb-left">
          <span class="pane-title">视窗模式</span>
          <n-button-group size="tiny">
            <n-button :type="stageViewMode === '2d' ? 'primary' : 'default'" @click="stageViewMode = '2d'">2D 光学</n-button>
            <n-button :type="stageViewMode === 'terrain' ? 'primary' : 'default'" @click="stageViewMode = 'terrain'">3D 地形</n-button>
            <n-button :type="stageViewMode === 'relief' ? 'primary' : 'default'" @click="stageViewMode = 'relief'">2.5D 形貌</n-button>
            <n-button :type="stageViewMode === 'twin' ? 'primary' : 'default'" @click="stageViewMode = 'twin'">3D 孪生</n-button>
          </n-button-group>
          <span class="tb-sep" />
          <n-button-group v-if="stageViewMode === '2d'" size="tiny">
            <n-button :type="viewMode === 'overlay' ? 'primary' : 'default'" @click="setViewMode('overlay')">叠加</n-button>
            <n-button :type="viewMode === 'binary' ? 'primary' : 'default'" @click="setViewMode('binary')">二值</n-button>
            <n-button :type="viewMode === 'diff' ? 'primary' : 'default'" @click="setViewMode('diff')">差分</n-button>
          </n-button-group>
          <span v-if="stageViewMode === '2d'" class="tb-sep" />
          <n-button-group v-if="stageViewMode === '2d'" size="tiny">
            <n-button :type="zoomMode === 'fit' ? 'primary' : 'default'" @click="zoomMode = 'fit'">适应</n-button>
            <n-button :type="zoomMode === '100' ? 'primary' : 'default'" @click="zoomMode = '100'">1:1</n-button>
          </n-button-group>
          <span v-if="stageViewMode === '2d'" class="tb-sep" />
          <n-space size="small" align="center">
            <n-checkbox v-model:checked="useLightComp" @update:checked="run">光照补偿</n-checkbox>
            <n-checkbox v-model:checked="usePoseAlign" @update:checked="onTogglePoseAlign">位姿配准</n-checkbox>
            <n-checkbox v-model:checked="showEdges" @update:checked="run">Canny</n-checkbox>
            <n-checkbox v-model:checked="showSegs" @update:checked="run">LSD</n-checkbox>
            <n-checkbox v-if="stageViewMode === '2d'" v-model:checked="showCrosshair">准星</n-checkbox>
          </n-space>
          <span class="tb-sep" />
          <n-button
            size="tiny"
            :type="webAiEnabled ? 'warning' : 'default'"
            :loading="webAiBusy && !webAiReady"
            @click="toggleWebAi"
          >
            {{ webAiEnabled ? (webAiBusy ? "Web AI 推理中..." : "Web AI 实时推理: 开") : "Web AI 实时推理" }}
          </n-button>
          <span v-if="webAiEnabled && webAiResult" class="tele-badge mono" :class="webAiResult.aiOk ? 'ok-badge' : 'ng-badge'">
            {{ webAiResult.aiLabel }} · {{ webAiResult.aiSubtype }} ({{ (webAiResult.aiConf * 100).toFixed(0) }}% / {{ webAiResult.inferMs }}ms)
          </span>
        </div>
        <div class="tb-right mono">
          <span class="tele-badge">节拍 {{ evalRes.cycle_ms.toFixed(1) }} ms</span>
          <span class="tele-badge">吞吐 {{ evalRes.throughput.toFixed(1) }} 件/s</span>
        </div>
      </div>

      <div class="canvas-stage" :class="{ 'zoom-100': stageViewMode === '2d' && zoomMode === '100' }">
        <div v-show="stageViewMode === '2d'" class="canvas-wrap">
          <canvas
            ref="canvasRef"
            :width="WORK_W"
            :height="WORK_H"
            :class="{ 'drag-mode': dragRoiMode }"
            @mousedown="onMouseDown"
            @mousemove="onMouseMove"
            @mouseleave="onMouseLeave"
          />
          <template v-if="showCrosshair && cursorPos">
            <div class="crosshair-h" :style="{ top: `${(cursorPos.y / WORK_H) * 100}%` }" />
            <div class="crosshair-v" :style="{ left: `${(cursorPos.x / WORK_W) * 100}%` }" />
          </template>
        </div>
        <Surface3DViewer
          v-if="stageViewMode === 'terrain' || stageViewMode === 'relief'"
          :mode="stageViewMode"
          :viz3d="evalRes.viz3d"
          :status="evalRes.status"
          :reason="evalRes.reason"
          :defect-count="evalRes.defects"
          :cycle-ms="evalRes.cycle_ms"
        />
        <DigitalTwin3D
          v-else-if="stageViewMode === 'twin'"
          :status="evalRes.status"
          :reason="evalRes.reason"
          :pose-dx="evalRes.poseDx"
          :pose-dy="evalRes.poseDy"
          :pose-deg="evalRes.poseDeg"
          :cycle-ms="evalRes.cycle_ms"
          :ai-label="records[0]?.ai_label || ''"
          :ai-subtype="records[0]?.ai_subtype || ''"
          :anomaly-score="records[0]?.anomaly_score || 0"
          :plc-enabled="plcEnabled"
          :ai-enabled="aiEnabled"
          :active-model="activeModel"
        />
        <video ref="videoRef" autoplay playsinline muted style="display:none" />
      </div>

      <div class="telemetry-strip mono">
        <span>ROI ({{ roi.x }}, {{ roi.y }}, {{ roi.w }}×{{ roi.h }})</span>
        <span>位姿 Δ({{ evalRes.poseDx >= 0 ? "+" : "" }}{{ evalRes.poseDx }}, {{ evalRes.poseDy >= 0 ? "+" : "" }}{{ evalRes.poseDy }}) {{ evalRes.poseDeg >= 0 ? "+" : "" }}{{ evalRes.poseDeg.toFixed(1) }}°</span>
        <span>坐标 {{ cursorPos ? `(${cursorPos.x}, ${cursorPos.y})` : "(--, --)" }}</span>
        <span>像素 {{ cursorPixel ? `Y=${cursorPixel.y} RGB(${cursorPixel.r},${cursorPixel.g},${cursorPixel.b})` : "--" }}</span>
        <span>比例尺 {{ mmPerPx > 0 ? `${mmPerPx.toFixed(3)} mm/px` : "像素模式" }}</span>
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
            <n-slider v-model:value="lightBias" :min="-85" :max="85" :step="1" style="width:150px" @update:value="scheduleRun" />
          </div>
          <span class="muted mono" style="font-size:11.5px">{{ tplStatus }}</span>
        </div>

        <div class="ctrl-band between">
          <div class="ctrl-group">
            <n-button size="tiny" type="primary" title="快捷键 T" @click="calibrateTemplate">标定模板 (K0)</n-button>
            <n-button size="tiny" type="success" title="快捷键 K" @click="archiveCurrent">编号存档 (K1)</n-button>
            <span class="dock-sep" />
            <n-button size="tiny" @click="triggerUpload">导入图片</n-button>
            <input ref="fileInputRef" type="file" accept="image/*" hidden @change="onFileUpload" />
            <n-button size="tiny" @click="toggleWebcam">{{ webcamActive ? "关闭相机" : "摄像头" }}</n-button>
            <n-button size="tiny" :type="dragRoiMode ? 'warning' : 'default'" @click="toggleDragRoi">框选 ROI</n-button>
            <n-button size="tiny" title="快捷键 R" @click="resetRoi">重置</n-button>
          </div>

          <div class="ctrl-group">
            <n-button size="tiny" :type="voiceAlertEnabled ? 'primary' : 'default'" @click="toggleVoice">
              语音: {{ voiceAlertEnabled ? "开" : "关" }}
            </n-button>
            <n-button size="tiny" :type="showAdvancedDock ? 'primary' : 'default'" @click="showAdvancedDock = !showAdvancedDock">
              比例尺与槽位 {{ showAdvancedDock ? "▴" : "▾" }}
            </n-button>
          </div>
        </div>

        <div v-if="showAdvancedDock" class="ctrl-band">
          <div class="ctrl-group">
            <span class="ctrl-key">比例尺 (mm)</span>
            <n-input-number v-model:value="refMm" size="tiny" :min="1" :max="500" :step="0.5" style="width:74px" />
            <n-button size="tiny" @click="calibrateScale">标定</n-button>
            <span class="dock-sep" />
            <span class="ctrl-key">模板槽位</span>
            <n-select v-model:value="activeSlot" size="tiny" :options="TEMPLATE_SLOTS" style="width:146px" />
            <n-button size="tiny" @click="saveSlot">存入</n-button>
            <n-button size="tiny" @click="loadSlot">加载</n-button>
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
          <span>几何量测</span>
          <span class="mono muted">{{ records.length }} 件 · 良率 {{ yieldRate }}%</span>
        </div>
        <table class="metro-table mono">
          <thead>
            <tr>
              <th>量测项</th>
              <th class="num">实测</th>
              <th class="num">基准</th>
              <th class="num">偏差</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in metricRows" :key="m.label">
              <td class="m-name">{{ m.label }}</td>
              <td class="num m-val">{{ m.valText }}</td>
              <td class="num m-ref">{{ m.refText }}</td>
              <td class="num m-delta" :style="{ color: m.color }">{{ m.deltaText }}</td>
            </tr>
          </tbody>
        </table>
        <div class="hist-block">
          <div class="hist-head mono">
            <span>ROI 灰度分布</span>
            <span>阈值 T={{ evalRes.thresh }} ({{ useLightComp ? "自适应" : "固定" }})</span>
          </div>
          <canvas ref="histCanvasRef" width="320" height="48" class="hist-canvas" />
        </div>
      </div>

      <div class="insp-section">
        <div class="insp-header"><span>缺陷定位</span></div>
        <div class="defect-note" :class="evalRes.defects > 0 ? 'alert' : 'clean'">
          {{ evalRes.defects > 0 ? `检出 ${evalRes.defects} 处缺料/轮廓差异（悬停高亮定位）` : "无局部缺料或轮廓差异" }}
        </div>
        <div v-if="evalRes.defectRects && evalRes.defectRects.length" class="defect-list">
          <div
            v-for="(box, idx) in evalRes.defectRects"
            :key="idx"
            class="defect-item mono"
            :class="{ active: activeDefectIdx === idx }"
            @mouseenter="highlightDefect(idx)"
            @mouseleave="highlightDefect(-1)"
          >
            <span class="defect-tag">#{{ idx + 1 }}</span>
            <span>({{ box[0] }}, {{ box[1] }})</span>
            <span class="muted">{{ box[2] }}×{{ box[3] }}px</span>
          </div>
        </div>
      </div>

      <div class="insp-section">
        <div class="insp-header">
          <span>K230D 投屏与遥控</span>
          <div style="display:flex;align-items:center;gap:6px">
            <span v-if="latestAiTag" class="ai-chip mono">{{ latestAiTag }}</span>
            <n-button size="tiny" :loading="syncingBoard" @click="syncFromBoard">同步 SD 卡</n-button>
            <span class="mono muted">{{ previewState.running ? "ONLINE" : "OFFLINE" }}</span>
          </div>
        </div>
        <div class="mirror-box">
          <img v-if="previewState.running && previewState.image_data_url" :src="previewState.image_data_url" alt="K230D 实时投屏" />
          <span v-else class="muted" style="font-size:11px">未联机（点击顶栏「连接 ({{ selectedPort }})」可同步画面）</span>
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
        <div class="pro-subhead">
          <span>硬件压榨 · 进阶遥控</span>
          <span class="mono muted">{{ activeModelLabel }}</span>
        </div>
        <div class="remote-grid">
          <n-button size="tiny" :type="activeModel === 'tritask' ? 'primary' : 'default'" @click="switchBoardModel('tritask')">
            TriTask
          </n-button>
          <n-button size="tiny" :type="activeModel === 'uni16' ? 'primary' : 'default'" @click="switchBoardModel('uni16')">
            Uni16 (16域)
          </n-button>
          <n-button size="tiny" :type="activeModel === 'custom' ? 'primary' : 'default'" @click="switchBoardModel('custom')">
            真机微调
          </n-button>
          <n-button size="tiny" :type="activeModel === 'pcore' ? 'warning' : 'default'" @click="switchBoardModel('pcore')">
            PatchCore
          </n-button>
          <n-button size="tiny" @click="sendRemote('CMD:PCORE_REG')">注册原型 (KEY0)</n-button>
          <n-button size="tiny" @click="sendRemote('CMD:PCORE_CLEAR')">清空原型库</n-button>
          <n-button size="tiny" :type="highFps ? 'primary' : 'default'" @click="toggleHighFps">
            高速投屏: {{ highFps ? "180ms" : "450ms" }}
          </n-button>
          <n-button size="tiny" :type="fastCh ? 'primary' : 'default'" @click="toggleFastCh">
            双通道 RGBP888: {{ fastCh ? "开" : "关" }}
          </n-button>
          <n-button size="tiny" :type="plcEnabled ? 'primary' : 'default'" @click="togglePlc">
            PLC 剔除: {{ plcEnabled ? "开" : "关" }}
          </n-button>
          <n-button size="tiny" class="span-2" @click="sendRemote('CMD:PLC_TEST')">PLC 脉冲测试 (IO42/43)</n-button>
        </div>
      </div>

      <div class="insp-section" style="border-bottom:none">
        <div class="insp-header clickable" @click="showTolPanel = !showTolPanel">
          <span>动态公差参数 {{ showTolPanel ? "▾" : "▸" }}</span>
          <n-button size="tiny" @click.stop="applyTolToBoard">下发板端</n-button>
        </div>
        <div v-if="showTolPanel" class="tol-grid">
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
import { ref, reactive, computed, watch, defineAsyncComponent, onMounted, onUnmounted } from "vue";
import { useMessage } from "naive-ui";
import { inspectorApi } from "../api/inspector";
import { PRESET_SAMPLES, TEMPLATE_SLOTS } from "../constants/inspectorConfig";
import { WORK_W, WORK_H, createDefaultRoi, evaluateFrame } from "../utils/visionEngine";

const Surface3DViewer = defineAsyncComponent(() => import("../components/Surface3DViewer.vue"));
const DigitalTwin3D = defineAsyncComponent(() => import("../components/DigitalTwin3D.vue"));

const props = defineProps({
  records: { type: Array, required: true },
  previewFrame: { type: Object, default: () => ({ running: false, image_data_url: "" }) },
  voiceAlertEnabled: { type: Boolean, required: true },
  tol: { type: Object, required: true },
  selectedPort: { type: String, default: "COM9" }
});
const emit = defineEmits(["archived", "update:voiceAlertEnabled", "calibrated", "update:tol"]);

const msg = useMessage();
const canvasRef = ref(null);
const histCanvasRef = ref(null);
const videoRef = ref(null);
const fileInputRef = ref(null);

const srcCanvas = document.createElement("canvas");
srcCanvas.width = WORK_W;
srcCanvas.height = WORK_H;
const srcCtx = srcCanvas.getContext("2d", { willReadFrequently: true });

const preset = ref("ok");
const stageViewMode = ref("2d");
const viewMode = ref("overlay");
const zoomMode = ref("fit");
const showAdvancedDock = ref(false);
const showTolPanel = ref(false);
const lightBias = ref(0);
const useLightComp = ref(true);
const usePoseAlign = ref(true);
const showEdges = ref(true);
const showSegs = ref(true);
const showCrosshair = ref(true);
const uploadedImage = ref(null);
const webcamActive = ref(false);
let webcamStream = null;
let animHandle = null;
let runRafId = null;

function scheduleRun() {
  if (runRafId !== null) return;
  runRafId = requestAnimationFrame(() => {
    runRafId = null;
    run();
  });
}

const roi = reactive(createDefaultRoi());
const tolAreaPct = ref(Math.round((props.tol.areaRatio ?? 0.12) * 100));
const tolPerimPct = ref(Math.round((props.tol.perimRatio ?? 0.15) * 100));
const tolCircPct = ref(Math.round((props.tol.circDiff ?? 0.18) * 100));
const tolDiff = ref(props.tol.diffThresh ?? 65);

const templateState = ref(null);
const tplStatus = ref("模板: 默认标准件");
const refMm = ref(50);
const mmPerPx = ref(parseFloat(localStorage.getItem("k230d_mm_per_px") || "0") || 0);
const activeSlot = ref("A");

const dragRoiMode = ref(false);
const cursorPos = ref(null);
const cursorPixel = ref(null);
let dragStart = null;
let dragCur = null;

const autoCount = ref(false);
const beepEnabled = ref(true);
const aiEnabled = ref(false);
const activeModel = ref("tritask");
const pcoreMode = ref(false);
const MODEL_LABELS = {
  tritask: "TriTask",
  uni16: "Uni16",
  custom: "Custom",
  pcore: "PatchCore",
};
const activeModelLabel = computed(() => MODEL_LABELS[activeModel.value] || "TriTask");
const highFps = ref(false);
const fastCh = ref(false);
const plcEnabled = ref(false);
const syncingBoard = ref(false);
const previewState = reactive({ running: false, image_data_url: "" });

const webAiEnabled = ref(false);
const webAiReady = ref(false);
const webAiBusy = ref(false);
const webAiResult = ref(null);
let webAiSeq = 0;
let webAiEngineMod = null;
let lastWebAiPromise = null;

watch(
  () => props.previewFrame,
  (pv) => {
    if (!pv) return;
    previewState.running = !!pv.running;
    previewState.image_data_url = pv.image_data_url || "";
  },
  { immediate: true, deep: true }
);

const evalRes = reactive({
  status: "OK", reason: "PASS", area: 0, perim: 0,
  circularity: 0, aspect: 0, seg_cnt: 0, straightness: 0, defects: 0, defectRects: [],
  cycle_ms: 0, throughput: 0, mask: null, cx: 0, cy: 0, angleRad: 0, angleDeg: 0,
  poseDx: 0, poseDy: 0, poseDeg: 0, bboxW: 0, hist: [], thresh: 128, viz3d: null
});
const activeDefectIdx = ref(-1);

const latestAiTag = computed(() => {
  const top = props.records[0];
  if (!top || !top.ai_label || top.ai_label === "GEO_ONLY") return "";
  const pct = top.ai_conf > 0 ? ` ${(top.ai_conf * 100).toFixed(0)}%` : "";
  const sub = top.ai_subtype && top.ai_subtype !== "good" ? ` · ${top.ai_subtype}` : "";
  const anom = top.anomaly_score > 0 ? ` (异常:${Number(top.anomaly_score).toFixed(2)})` : "";
  return `${top.ai_label}${sub}${pct}${anom}`;
});

const lightText = computed(() =>
  lightBias.value === 0 ? "0%" : (lightBias.value > 0 ? `+${lightBias.value}` : `${lightBias.value}`)
);
const lastCode = computed(() => (props.records.length ? props.records[0].part_code : "--"));
const yieldRate = computed(() => {
  if (!props.records.length) return "--";
  const ok = props.records.filter((r) => r.status === "OK").length;
  return ((ok * 100) / props.records.length).toFixed(1);
});

function barInfo(diff, maxTol) {
  const pct = Math.min(100, Math.max(6, Math.round((Math.abs(diff) / Math.max(0.001, maxTol)) * 100)));
  const color = Math.abs(diff) > maxTol ? "#dc2626" : (pct > 70 ? "#d97706" : "#16a34a");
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

  const aMm = mmPerPx.value > 0 ? ` / ${(evalRes.area * mmPerPx.value * mmPerPx.value).toFixed(1)}mm²` : "";
  const pMm = mmPerPx.value > 0 ? ` / ${(evalRes.perim * mmPerPx.value).toFixed(1)}mm` : "";
  const stTol = Number(props.tol.straightnessPx ?? 18.0);
  const stMm = mmPerPx.value > 0 ? ` / ${(evalRes.straightness * mmPerPx.value).toFixed(2)}mm` : "";

  return [
    { label: "面积", valText: `${evalRes.area}${aMm}`, refText: `${tpl.area}`, deltaText: `${aDiff >= 0 ? "+" : ""}${(aDiff * 100).toFixed(1)}%`, ...barInfo(aDiff, props.tol.areaRatio) },
    { label: "周长", valText: `${evalRes.perim}${pMm}`, refText: `${tpl.perim}`, deltaText: `${pDiff >= 0 ? "+" : ""}${(pDiff * 100).toFixed(1)}%`, ...barInfo(pDiff, props.tol.perimRatio) },
    { label: "圆度", valText: evalRes.circularity.toFixed(3), refText: tpl.circularity.toFixed(3), deltaText: `${cDiff >= 0 ? "+" : ""}${cDiff.toFixed(3)}`, ...barInfo(cDiff, props.tol.circDiff) },
    { label: "长宽比", valText: evalRes.aspect.toFixed(2), refText: tpl.aspect.toFixed(2), deltaText: `${aspDiff >= 0 ? "+" : ""}${aspDiff.toFixed(2)}`, ...barInfo(aspDiff, props.tol.aspectDiff) },
    { label: "LSD棱边", valText: `${evalRes.seg_cnt}`, refText: `${tSeg}`, deltaText: `${sDiff >= 0 ? "+" : ""}${sDiff}`, ...barInfo(sDiff, props.tol.segDiff) },
    { label: "直线度", valText: `${Number(evalRes.straightness || 0).toFixed(1)}px${stMm}`, refText: `≤${stTol.toFixed(0)}px`, deltaText: evalRes.straightness <= stTol ? "合格" : "超差", ...barInfo(evalRes.straightness || 0, stTol) }
  ];
});

function drawHistogram(hist, thresh) {
  const c = histCanvasRef.value;
  if (!c || !Array.isArray(hist) || !hist.length) return;
  const ctx = c.getContext("2d");
  const w = c.width;
  const h = c.height;
  ctx.fillStyle = "#f4f7fc";
  ctx.fillRect(0, 0, w, h);

  const bins = hist.length;
  const step = w / bins;
  const barW = Math.max(2, step - 1);
  const tBin = (thresh / 255) * bins;

  for (let i = 0; i < bins; i++) {
    const bh = Math.max(1, Math.round(hist[i] * (h - 6)));
    ctx.fillStyle = i < tBin ? "#1d4ed8" : "#94a3b8";
    ctx.fillRect(Math.round(i * step), h - bh, Math.floor(barW), bh);
  }

  const tx = Math.max(1, Math.min(w - 2, Math.round((thresh / 255) * w)));
  ctx.save();
  ctx.strokeStyle = "#dc2626";
  ctx.lineWidth = 1.5;
  ctx.setLineDash([3, 2]);
  ctx.beginPath();
  ctx.moveTo(tx + 0.5, 0);
  ctx.lineTo(tx + 0.5, h);
  ctx.stroke();
  ctx.restore();
}

function drawAiBoxesOverlay(outCtx, aiRes) {
  if (!outCtx || !aiRes) return;
  const boxes = aiRes.heatBoxes || [];
  for (const [hx, hy, hw, hh] of boxes) {
    outCtx.save();
    outCtx.strokeStyle = "#f97316";
    outCtx.lineWidth = 3;
    outCtx.setLineDash([8, 4]);
    outCtx.strokeRect(hx, hy, hw, hh);
    outCtx.setLineDash([]);
    outCtx.fillStyle = "rgba(234, 88, 12, 0.9)";
    outCtx.fillRect(hx, Math.max(6, hy - 22), 144, 20);
    outCtx.fillStyle = "#ffffff";
    outCtx.font = "bold 13px 'Segoe UI', Consolas, sans-serif";
    outCtx.fillText(`AI:${aiRes.aiSubtype} ${(aiRes.aiConf * 100).toFixed(0)}%`, hx + 5, Math.max(20, hy - 7));
    outCtx.restore();
  }
}

function getAiCropSpec() {
  const img = uploadedImage.value;
  if (img) {
    const scale = Math.min((roi.w - 80) / img.width, (roi.h - 80) / img.height);
    const dw = img.width * scale;
    const dh = img.height * scale;
    return {
      source: img,
      cropRect: { x: 0, y: 0, w: img.width, h: img.height },
      displayRect: {
        x: Math.round((WORK_W - dw) / 2),
        y: Math.round((WORK_H - dh) / 2),
        w: Math.round(dw),
        h: Math.round(dh),
      },
    };
  }
  return {
    source: srcCtx.canvas,
    cropRect: { ...roi },
    displayRect: { ...roi },
  };
}

async function runWebAiPass(seqToken, outCtx) {
  if (!webAiEnabled.value) return;
  webAiBusy.value = true;
  try {
    if (!webAiEngineMod) {
      webAiEngineMod = await import("../utils/webAiEngine");
    }
    const spec = getAiCropSpec();
    const aiRes = await webAiEngineMod.runWebTriTaskInference(
      spec.source,
      spec.cropRect,
      spec.displayRect,
      0.65,
      0.45
    );
    if (seqToken !== webAiSeq || !webAiEnabled.value) return;
    webAiReady.value = true;
    webAiResult.value = aiRes;
    if (aiRes.prob28) {
      evalRes.viz3d = webAiEngineMod.mergeHeatmapIntoViz3d(evalRes.viz3d, aiRes.prob28, aiRes);
    }
    if (!aiRes.aiOk && (evalRes.status === "OK" || (uploadedImage.value && evalRes.reason === "DEFECT_LOC"))) {
      evalRes.status = "NG";
      evalRes.reason = `AI_${String(aiRes.aiSubtype || "NG").toUpperCase()}`;
    }
    drawAiBoxesOverlay(outCtx, aiRes);
  } catch (err) {
    if (seqToken === webAiSeq) {
      msg.warning(`Web AI 推理失败: ${err?.message || err}`);
      webAiEnabled.value = false;
    }
  } finally {
    if (seqToken === webAiSeq) webAiBusy.value = false;
  }
}

async function toggleWebAi() {
  webAiEnabled.value = !webAiEnabled.value;
  if (!webAiEnabled.value) {
    webAiResult.value = null;
    run();
    return;
  }
  msg.info("正在按需加载 onnxruntime-web WASM 推理引擎...");
  run();
}

function run() {
  if (!canvasRef.value) return null;
  const outCtx = canvasRef.value.getContext("2d", { willReadFrequently: true });
  const dragBox =
    dragRoiMode.value && dragStart && dragCur
      ? { x: Math.min(dragStart.x, dragCur.x), y: Math.min(dragStart.y, dragCur.y), w: Math.abs(dragCur.x - dragStart.x), h: Math.abs(dragCur.y - dragStart.y) }
      : null;

  const res = evaluateFrame({
    srcCtx, outCtx, roi, tol: props.tol,
    preset: preset.value, lightBias: lightBias.value,
    useLightComp: useLightComp.value, showEdges: showEdges.value,
    showSegs: showSegs.value, uploadedImage: uploadedImage.value,
    webcamActive: webcamActive.value, videoEl: videoRef.value,
    templateState: templateState.value, dragBox, viewMode: viewMode.value,
    highlightDefectIdx: activeDefectIdx.value,
    usePoseAlign: usePoseAlign.value
  });

  Object.assign(evalRes, res);
  if (Array.isArray(res.hist)) {
    drawHistogram(res.hist, res.thresh ?? 128);
  }
  if (activeDefectIdx.value >= (res.defectRects?.length || 0)) {
    activeDefectIdx.value = -1;
  }
  if (!templateState.value && res.resolvedTemplate) {
    templateState.value = res.resolvedTemplate;
    emit("calibrated", res.resolvedTemplate);
  }
  if (webAiEnabled.value) {
    const seq = ++webAiSeq;
    lastWebAiPromise = runWebAiPass(seq, outCtx);
  } else {
    lastWebAiPromise = null;
  }
  return res;
}

function selectPreset(k) { uploadedImage.value = null; activeDefectIdx.value = -1; preset.value = k; run(); }
function setViewMode(m) { viewMode.value = m; run(); }
function highlightDefect(idx) { activeDefectIdx.value = idx; run(); }
function onTogglePoseAlign() {
  run();
  sendRemote(usePoseAlign.value ? "CMD:ALIGN_ON" : "CMD:ALIGN_OFF", true);
}

function calibrateTemplate() {
  const res = run();
  if (!res || res.area < 800) { msg.error("未检测到有效零件"); return; }
  templateState.value = {
    mask: new Uint8Array(res.mask),
    area: res.area, perim: res.perim, circularity: res.circularity, aspect: res.aspect, segCnt: res.seg_cnt,
    cx: res.cx, cy: res.cy, angleRad: res.angleRad, angleDeg: res.angleDeg
  };
  emit("calibrated", templateState.value);
  tplStatus.value = `已标定 (${res.area}px/${res.seg_cnt}边)`;
  run();
  msg.success("标准模板标定成功");
}

async function archiveCurrent() {
  run();
  if (webAiEnabled.value && lastWebAiPromise) {
    try {
      await lastWebAiPromise;
    } catch {
      /* fallback safely */
    }
  }
  const dataUrl = canvasRef.value.toDataURL("image/jpeg", 0.9);
  const ai = webAiEnabled.value && webAiResult.value ? webAiResult.value : null;
  let hmB64 = "";
  if (ai?.prob28) {
    const u8 = new Uint8Array(784);
    for (let i = 0; i < 784; i++) u8[i] = Math.max(0, Math.min(255, Math.round(ai.prob28[i] * 255)));
    let binStr = "";
    for (let i = 0; i < u8.length; i++) binStr += String.fromCharCode(u8[i]);
    hmB64 = btoa(binStr);
  }
  const out = await inspectorApi.archiveRecord({
    status: evalRes.status, reason: evalRes.reason, area: evalRes.area,
    perim: evalRes.perim, circularity: evalRes.circularity, aspect: evalRes.aspect,
    seg_cnt: evalRes.seg_cnt, straightness: evalRes.straightness || 0,
    defects: evalRes.defects + (ai?.heatBoxes?.length || 0), cycle_ms: evalRes.cycle_ms,
    pose_dx: evalRes.poseDx, pose_dy: evalRes.poseDy, pose_deg: evalRes.poseDeg,
    ai_label: ai ? ai.aiLabel : (aiEnabled.value ? "AI_SIM" : "GEO_ONLY"),
    ai_conf: ai ? ai.aiConf : 0,
    ai_subtype: ai ? ai.aiSubtype : "",
    anomaly_score: ai ? ai.anomalyScore : 0,
    ai_mode: ai ? "tritask_wasm" : "tritask",
    ai_heatmap_shape: hmB64 ? [28, 28] : [],
    ai_heatmap_b64: hmB64,
    image_data_url: dataUrl, source: "sim"
  });
  if (out.ok) {
    msg.success(`已归档 ${out.record.part_code} (${out.record.status})`);
    emit("archived");
  }
}

function triggerUpload() { fileInputRef.value.click(); }
function onFileUpload(e) {
  const file = e.target.files?.[0];
  if (!file) return;
  const img = new Image();
  img.onload = () => { uploadedImage.value = img; run(); msg.info(`已加载「${file.name}」`); };
  img.src = URL.createObjectURL(file);
  e.target.value = "";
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
  return {
    x: Math.max(0, Math.min(WORK_W - 1, Math.round(((e.clientX - rect.left) / rect.width) * WORK_W))),
    y: Math.max(0, Math.min(WORK_H - 1, Math.round(((e.clientY - rect.top) / rect.height) * WORK_H)))
  };
}
function onMouseDown(e) { if (dragRoiMode.value) { dragStart = canvasCoords(e); dragCur = dragStart; } }
function onMouseMove(e) {
  const pt = canvasCoords(e);
  cursorPos.value = pt;
  const px = srcCtx.getImageData(pt.x, pt.y, 1, 1).data;
  cursorPixel.value = {
    r: px[0],
    g: px[1],
    b: px[2],
    y: Math.round(0.299 * px[0] + 0.587 * px[1] + 0.114 * px[2])
  };
  if (dragRoiMode.value && dragStart) { dragCur = pt; run(); }
}
function onMouseLeave() {
  cursorPos.value = null;
  cursorPixel.value = null;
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
  store[activeSlot.value] = {
    area: evalRes.area, perim: evalRes.perim, circularity: evalRes.circularity, aspect: evalRes.aspect, segCnt: evalRes.seg_cnt,
    cx: evalRes.cx, cy: evalRes.cy, angleRad: evalRes.angleRad, angleDeg: evalRes.angleDeg,
    roi: { ...roi }, mask: Array.from(evalRes.mask), tol: { ...props.tol }
  };
  localStorage.setItem("k230d_tpl_slots", JSON.stringify(store));
  templateState.value = {
    mask: new Uint8Array(evalRes.mask), area: evalRes.area, perim: evalRes.perim, circularity: evalRes.circularity, aspect: evalRes.aspect, segCnt: evalRes.seg_cnt,
    cx: evalRes.cx, cy: evalRes.cy, angleRad: evalRes.angleRad, angleDeg: evalRes.angleDeg
  };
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
    templateState.value = {
      mask: new Uint8Array(item.mask), area: item.area, perim: item.perim, circularity: item.circularity, aspect: item.aspect, segCnt: item.segCnt,
      cx: item.cx ?? roi.w * 0.5, cy: item.cy ?? roi.h * 0.5, angleRad: item.angleRad ?? 0, angleDeg: item.angleDeg ?? 0
    };
    if (item.tol) {
      emit("update:tol", item.tol);
      tolAreaPct.value = Math.round((item.tol.areaRatio ?? 0.12) * 100);
      tolPerimPct.value = Math.round((item.tol.perimRatio ?? 0.15) * 100);
      tolCircPct.value = Math.round((item.tol.circDiff ?? 0.18) * 100);
      tolDiff.value = item.tol.diffThresh ?? tolDiff.value;
    }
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

async function syncFromBoard() {
  syncingBoard.value = true;
  try {
    const out = await inspectorApi.syncBoard(props.selectedPort || "COM9");
    if (out?.ok) {
      msg.success(out.message || "已同步板端存档");
      emit("archived");
    } else {
      msg.warning(out?.message || "同步板端存档失败");
    }
  } catch (err) {
    msg.error(`同步失败: ${err?.message || "网络异常"}`);
  } finally {
    syncingBoard.value = false;
  }
}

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
async function switchBoardModel(key) {
  if (await sendRemote(`CMD:MODEL:${key}`)) {
    activeModel.value = key;
    pcoreMode.value = key === "pcore";
  }
}
async function toggleHighFps() { const n = !highFps.value; if (await sendRemote(n ? "CMD:FPS_HIGH" : "CMD:FPS_NORM")) highFps.value = n; }
async function toggleFastCh() { const n = !fastCh.value; if (await sendRemote(n ? "CMD:FAST_ON" : "CMD:FAST_OFF")) fastCh.value = n; }
async function togglePlc() { const n = !plcEnabled.value; if (await sendRemote(n ? "CMD:PLC_ON" : "CMD:PLC_OFF")) plcEnabled.value = n; }

function emitTolPatch() {
  emit("update:tol", {
    areaRatio: tolAreaPct.value / 100.0,
    perimRatio: tolPerimPct.value / 100.0,
    circDiff: tolCircPct.value / 100.0,
    diffThresh: tolDiff.value
  });
}

function onTolChange() {
  emitTolPatch();
  scheduleRun();
}
function applyTolToBoard() {
  emitTolPatch();
  run();
  sendRemote(`CMD:TOL:${(tolAreaPct.value / 100).toFixed(2)},${(tolPerimPct.value / 100).toFixed(2)},${(tolCircPct.value / 100).toFixed(2)},${tolDiff.value}`);
}

function onKeyDown(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const tag = e.target?.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target?.isContentEditable) return;
  const k = e.key.toLowerCase();
  if (k === "k") {
    e.preventDefault();
    archiveCurrent();
  } else if (k === "t") {
    e.preventDefault();
    calibrateTemplate();
  } else if (k === "r") {
    e.preventDefault();
    resetRoi();
  }
}

onMounted(() => {
  window.addEventListener("mouseup", onMouseUp);
  window.addEventListener("keydown", onKeyDown);
  run(); run();
});

onUnmounted(() => {
  window.removeEventListener("mouseup", onMouseUp);
  window.removeEventListener("keydown", onKeyDown);
  if (runRafId !== null) cancelAnimationFrame(runRafId);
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
  background: #edf2f9;
}

.viewport-pane {
  display: flex;
  flex-direction: column;
  padding: 8px 12px;
  border-right: 1px solid #d5dfee;
  background: #edf2f9;
  min-height: 0;
  overflow-y: auto;
}

.pane-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
  gap: 8px;
  flex-wrap: wrap;
}

.tb-left, .tb-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.pane-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: 0.02em;
}

.tb-sep,
.dock-sep {
  display: inline-block;
  width: 1px;
  height: 14px;
  background: #cbd7ea;
  margin: 0 2px;
}

.tele-badge {
  font-size: 12px;
  font-weight: 600;
  color: #1e40af;
  background: #ffffff;
  border: 1px solid #bfdbfe;
  padding: 2px 8px;
  border-radius: 2px;
}
.tele-badge.ok-badge {
  color: #15803d;
  background: #f0fdf4;
  border-color: #bbf7d0;
}
.tele-badge.ng-badge {
  color: #b91c1c;
  background: #fef2f2;
  border-color: #fecaca;
}

.canvas-stage {
  flex: 1;
  min-height: 290px;
  background: #0f172a;
  background-image:
    linear-gradient(rgba(59, 130, 246, 0.14) 1px, transparent 1px),
    linear-gradient(90deg, rgba(59, 130, 246, 0.14) 1px, transparent 1px);
  background-size: 24px 24px;
  border: 1px solid #cbd7ea;
  border-radius: 2px 2px 0 0;
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 8px;
  overflow: hidden;
}

.canvas-stage.zoom-100 {
  overflow: auto;
  justify-content: flex-start;
  align-items: flex-start;
}

.canvas-wrap {
  position: relative;
  display: inline-block;
  line-height: 0;
}

.crosshair-h,
.crosshair-v {
  position: absolute;
  pointer-events: none;
  z-index: 2;
}

.crosshair-h {
  left: 0;
  right: 0;
  height: 1px;
  border-top: 1px dashed rgba(56, 189, 248, 0.65);
}

.crosshair-v {
  top: 0;
  bottom: 0;
  width: 1px;
  border-left: 1px dashed rgba(56, 189, 248, 0.65);
}

.canvas-stage canvas {
  max-width: 100%;
  max-height: 540px;
  width: auto;
  height: auto;
  aspect-ratio: 4 / 3;
  display: block;
  border: 1px solid #334155;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.25);
}

.canvas-stage.zoom-100 canvas {
  max-width: none;
  max-height: none;
  width: 1280px;
  height: 960px;
}

.canvas-stage canvas.drag-mode { cursor: crosshair; }

.telemetry-strip {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  background: #ffffff;
  border: 1px solid #d5dfee;
  border-top: none;
  border-radius: 0 0 2px 2px;
  font-size: 12px;
  font-weight: 500;
  color: #334155;
}

.bench-controls {
  margin-top: 6px;
  background: #ffffff;
  border: 1px solid #d5dfee;
  border-radius: 2px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ctrl-band {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 6px;
  border-bottom: 1px solid #eef2f8;
}

.ctrl-band:last-child {
  padding-bottom: 0;
  border-bottom: none;
}

.ctrl-band.between { justify-content: space-between; }
.ctrl-group { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ctrl-key { font-size: 12.5px; color: #334155; font-weight: 600; }
.readout-pill {
  display: inline-block;
  padding: 1px 6px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 2px;
  color: #1e40af;
}
.slider-group { display: flex; align-items: center; gap: 10px; }

/* 右侧仪器检查器 */
.inspector-pane {
  background: #ffffff;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow-y: auto;
}

.insp-section {
  padding: 9px 12px;
  border-bottom: 1px solid #e6edf7;
}

.insp-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12.5px;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 6px;
  letter-spacing: 0.02em;
}

.insp-header.clickable {
  cursor: pointer;
  user-select: none;
}

.insp-header.clickable:hover {
  color: #1d4ed8;
}

.verdict-strip {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 10px;
  border: 1px solid #d5dfee;
  border-left-width: 3px;
  border-radius: 2px;
}
.verdict-strip.ok { background: #f0fdf4; border-color: #bbf7d0; border-left-color: #16a34a; }
.verdict-strip.ng { background: #fef2f2; border-color: #fecaca; border-left-color: #dc2626; }
.insp-sub { font-size: 11px; color: #64748b; }
.verdict-txt { font-size: 16px; font-weight: 700; color: #0f172a; }
.code-chip { font-size: 11.5px; background: #f4f7fc; border: 1px solid #cbd7ea; color: #1e40af; padding: 2px 7px; border-radius: 2px; }

/* 工业量测对照表 */
.metro-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}
.metro-table th {
  text-align: left;
  font-weight: 600;
  color: #475569;
  font-size: 11.5px;
  padding: 3px 4px 5px;
  border-bottom: 1px solid #d5dfee;
}
.metro-table td {
  padding: 5px 4px;
  border-bottom: 1px solid #eef2f8;
}
.metro-table tr:last-child td { border-bottom: none; }
.metro-table .num { text-align: right; }
.metro-table .m-name { color: #1e293b; font-family: var(--font-ui); font-weight: 600; }
.metro-table .m-val { color: #0f172a; font-weight: 700; }
.metro-table .m-ref { color: #475569; }
.metro-table .m-delta { font-weight: 700; }

.hist-block {
  margin-top: 7px;
  padding-top: 6px;
  border-top: 1px dashed #d5dfee;
}
.hist-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 4px;
}
.hist-canvas {
  width: 100%;
  height: 48px;
  display: block;
  border: 1px solid #d5dfee;
  border-radius: 2px;
}

.defect-note { padding: 6px 8px; font-size: 12px; border-radius: 2px; }
.defect-note.clean { background: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; }
.defect-note.alert { background: #fef2f2; color: #991b1b; border: 1px solid #fecaca; }
.defect-list { display: flex; flex-direction: column; gap: 4px; margin-top: 6px; max-height: 92px; overflow-y: auto; }
.defect-item { display: flex; justify-content: space-between; align-items: center; padding: 4px 8px; font-size: 11.5px; background: #fff5f5; border: 1px solid #fecaca; color: #991b1b; border-radius: 2px; cursor: pointer; transition: all 0.12s; }
.defect-item:hover, .defect-item.active { background: #fef3c7; border-color: #d97706; color: #92400e; }
.defect-tag { font-weight: 700; color: #dc2626; }
.defect-item.active .defect-tag { color: #b45309; }

.mirror-box { background: #f4f7fc; border: 1px solid #d5dfee; border-radius: 2px; min-height: 76px; display: flex; align-items: center; justify-content: center; padding: 6px; text-align: center; margin-bottom: 6px; }
.mirror-box img { width: 100%; display: block; border-radius: 2px; }
.ai-chip { font-size: 11px; padding: 1px 6px; border-radius: 2px; background: #eff6ff; border: 1px solid #bfdbfe; color: #1d4ed8; font-weight: 600; }
.remote-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
.remote-grid .span-2 { grid-column: span 2; }
.pro-subhead { display: flex; justify-content: space-between; align-items: center; font-size: 11px; font-weight: 600; color: #475569; margin: 8px 0 4px; padding-top: 6px; border-top: 1px dashed #d5dfee; }
.tol-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 10px; }
.tol-lbl { font-size: 11.5px; color: #475569; }
.muted { color: #64748b; }

@media (max-width: 1080px) {
  .split-bench {
    display: flex;
    flex-direction: column;
    overflow-y: auto;
    height: 100%;
  }
  .viewport-pane {
    flex: 0 0 auto;
    overflow-y: visible;
    border-right: none;
    border-bottom: 1px solid #d5dfee;
  }
  .inspector-pane {
    flex: 0 0 auto;
    overflow-y: visible;
  }
  .canvas-stage {
    min-height: 220px;
  }
}
</style>
