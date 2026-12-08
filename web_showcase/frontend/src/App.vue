<template>
  <n-config-provider :theme="null" :theme-overrides="themeOverrides">
    <n-message-provider>
      <WorkstationShell
        v-model:activeTab="activeTab"
        :live-polling="livePolling"
        :ws-status="wsStatus"
        :stream-status="streamStatus"
        :record-count="records.length"
        :last-code="lastCode"
        :selected-port="selectedPort"
        :port-options="portOptions"
        :toast="toast"
        @update:selected-port="updateSelectedPort"
        @refresh-ports="refreshPorts"
        @toggle-poll="toggleWsSync"
        @toggle-stream="toggleStream"
        @clear-all="clearAllRecords"
      >
        <LiveBenchView
          v-show="activeTab === 'live'"
          :records="records"
          :preview-frame="previewFrame"
          :voice-alert-enabled="voiceAlertEnabled"
          :tol="tol"
          :selected-port="selectedPort"
          @archived="refreshAll"
          @update:voice-alert-enabled="voiceAlertEnabled = $event"
          @calibrated="syncTemplateState"
          @update:tol="updateTol"
        />
        <AnalyticsView
          v-if="activeTab === 'analytics'"
          :records="records"
          :tol="tol"
          @reload="refreshAll"
        />
        <GalleryView
          v-if="activeTab === 'gallery'"
          :records="records"
          @reviewed="refreshAll"
        />
        <EvalView
          v-if="activeTab === 'eval'"
          :template-state="templateState"
          :tol="tol"
        />
        <SystemView
          v-if="activeTab === 'architecture'"
          :board-path="boardPath"
          :board-code="boardCode"
          :model-info="modelInfo"
        />
      </WorkstationShell>
    </n-message-provider>
  </n-config-provider>
</template>

<script setup>
import { defineAsyncComponent, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { NConfigProvider, NMessageProvider } from "naive-ui";
import { inspectorApi } from "./api/inspector";
import { createInspectorSocket } from "./api/wsClient";
import WorkstationShell from "./layouts/WorkstationShell.vue";
import LiveBenchView from "./views/LiveBenchView.vue";
const AnalyticsView = defineAsyncComponent(() => import("./views/AnalyticsView.vue"));
const GalleryView = defineAsyncComponent(() => import("./views/GalleryView.vue"));
const EvalView = defineAsyncComponent(() => import("./views/EvalView.vue"));
const SystemView = defineAsyncComponent(() => import("./views/SystemView.vue"));

const themeOverrides = {
  common: {
    bodyColor: "#edf2f9",
    cardColor: "#ffffff",
    modalColor: "#ffffff",
    popoverColor: "#ffffff",
    tableColor: "#ffffff",
    borderColor: "#d5dfee",
    primaryColor: "#1d4ed8",
    primaryColorHover: "#1e40af",
    primaryColorPressed: "#1e3a8a",
    successColor: "#16a34a",
    errorColor: "#dc2626",
    warningColor: "#d97706",
    textColorBase: "#0f172a",
    textColor1: "#0f172a",
    textColor2: "#475569",
    textColor3: "#64748b",
    borderRadius: "2px",
    borderRadiusSmall: "2px",
    fontFamily: '"Microsoft YaHei UI", "PingFang SC", "Segoe UI", system-ui, sans-serif',
    fontFamilyMono: '"Cascadia Mono", "Consolas", monospace',
  },
  DataTable: {
    thColor: "#f4f7fc",
    tdColor: "#ffffff",
    tdColorHover: "#eff6ff",
    borderColor: "#d5dfee",
    thTextColor: "#1e293b",
    tdTextColor: "#0f172a",
    thFontWeight: "600",
    fontSizeSmall: "13px",
  },
  Message: {
    color: "#ffffff",
    colorSuccess: "#ffffff",
    colorInfo: "#ffffff",
    colorWarning: "#ffffff",
    colorError: "#ffffff",
    textColor: "#0f172a",
    textColorSuccess: "#0f172a",
    textColorInfo: "#0f172a",
    textColorWarning: "#0f172a",
    textColorError: "#0f172a",
    boxShadow: "0 4px 14px rgba(15, 23, 42, 0.12)",
    borderRadius: "2px",
  },
  Button: {
    heightTiny: "26px",
    heightSmall: "30px",
    fontSizeTiny: "12.5px",
    fontSizeSmall: "13px",
    paddingTiny: "0 10px",
    paddingSmall: "0 12px",
    borderRadiusTiny: "2px",
    borderRadiusSmall: "2px",
    fontWeight: "600",
    color: "#ffffff",
    colorHover: "#f4f7fc",
    colorPressed: "#e6edf7",
    border: "1px solid #cbd7ea",
    borderHover: "1px solid #93aee0",
    textColor: "#1e293b",
    textColorHover: "#1d4ed8",
    colorPrimary: "#1d4ed8",
    colorHoverPrimary: "#1e40af",
    colorPressedPrimary: "#1e3a8a",
    colorFocusPrimary: "#1d4ed8",
    borderPrimary: "1px solid #1d4ed8",
    borderHoverPrimary: "1px solid #1e40af",
    borderPressedPrimary: "1px solid #1e3a8a",
    borderFocusPrimary: "1px solid #1d4ed8",
    textColorPrimary: "#ffffff",
    textColorHoverPrimary: "#ffffff",
    textColorPressedPrimary: "#ffffff",
    textColorFocusPrimary: "#ffffff",
  },
};

const activeTab = ref("live");
const livePolling = ref(true);
const wsStatus = ref("connecting");
const voiceAlertEnabled = ref(false);
const records = ref([]);
const previewFrame = ref({ running: false, image_data_url: "" });
const boardPath = ref("case2_part_inspector.py");
const boardCode = ref("");
const modelInfo = ref(null);
const lastCode = ref("INIT");
const DEFAULT_PORTS = ["COM9", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM10", "COM11", "COM12"].map((p) => ({ label: p, value: p }));
const selectedPort = ref(localStorage.getItem("k230d_serial_port") || "COM9");
const portOptions = ref(DEFAULT_PORTS);
const toast = ref({ id: 0, type: "info", text: "" });
const streamStatus = ref({
  running: false,
  port: "COM9",
  has_frame: false,
  last_verdict: null,
});

function pushToast(type, text) {
  toast.value = { id: Date.now() + Math.random(), type, text };
}

function updateSelectedPort(port) {
  selectedPort.value = port || "COM9";
  localStorage.setItem("k230d_serial_port", selectedPort.value);
}

async function refreshPorts() {
  try {
    const data = await inspectorApi.getPorts();
    const detected = (data?.ports || []).map((p) => ({
      label: p.description && p.description !== p.device ? `${p.device} (${p.description})` : p.device,
      value: p.device,
    }));
    const seen = new Set(detected.map((o) => o.value));
    const merged = [...detected];
    if (selectedPort.value && !seen.has(selectedPort.value)) {
      merged.unshift({ label: selectedPort.value, value: selectedPort.value });
      seen.add(selectedPort.value);
    }
    for (const def of DEFAULT_PORTS) {
      if (!seen.has(def.value)) merged.push(def);
    }
    portOptions.value = merged;
  } catch {
    // 忽略端口枚举失败，保留默认端口列表
  }
}

const templateState = ref({
  calibrated: false,
  area: 0,
  perim: 0,
  circularity: 0,
  aspect: 0,
  segCnt: 0,
  mask: null,
  rw: 0,
  rh: 0,
});

const tol = reactive({
  areaRatio: 0.12,
  perimRatio: 0.15,
  circDiff: 0.18,
  aspectDiff: 0.20,
  segDiff: 1,
  diffThresh: 65,
});

function updateTol(patch) {
  if (patch) Object.assign(tol, patch);
}

let lastSpokenId = null;
let recordsInitialized = false;
let socketClient = null;

function syncTemplateState(tpl) {
  if (tpl) templateState.value = { ...tpl };
}

function triggerVoiceAlert(reason) {
  if (!voiceAlertEnabled.value || typeof window === "undefined" || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(`警告，检测到异常零件，原因：${reason || "不合格"}`);
    utter.lang = "zh-CN";
    utter.rate = 1.1;
    window.speechSynthesis.speak(utter);
  } catch {
    // 忽略语音播报异常
  }
}

function normalizeRecords(list) {
  const arr = Array.isArray(list) ? list : [];
  return arr
    .map((r) => {
      const imageUrl = r.image_url || (r.image_file ? `/qc_images/${r.image_file}` : "");
      const id = r.id ?? r.seq_id ?? r.part_code ?? `${r.timestamp}_${r.area}`;
      return { ...r, id, image_url: imageUrl };
    })
    .sort((a, b) => (Number(b.seq_id) || 0) - (Number(a.seq_id) || 0));
}

function applyRecords(list) {
  const normalized = normalizeRecords(list);
  records.value = normalized;
  if (normalized.length) {
    const top = normalized[0];
    lastCode.value = `${top.part_code || ""} ${top.status}:${top.reason || "PASS"}`.trim();
    if (!recordsInitialized) {
      lastSpokenId = top.id;
    } else if (top.status !== "OK" && top.id !== lastSpokenId) {
      lastSpokenId = top.id;
      triggerVoiceAlert(top.reason);
    }
  } else {
    lastCode.value = "EMPTY";
    lastSpokenId = null;
  }
  recordsInitialized = true;
}

function handleWsSnapshot(msg) {
  if (Array.isArray(msg.records)) {
    applyRecords(msg.records);
  }
  if (msg.stream_status) {
    streamStatus.value = msg.stream_status;
  }
  if (msg.preview) {
    previewFrame.value = msg.preview;
  }
}

async function fetchRecords() {
  try {
    const data = await inspectorApi.getRecords();
    applyRecords(data.records || []);
  } catch {
    // 初始加载容错
  }
}

async function fetchStreamStatus() {
  try {
    const st = await inspectorApi.getStreamStatus();
    streamStatus.value = st;
  } catch {
    // 忽略串口状态异常
  }
}

async function fetchBoardCode() {
  try {
    const data = await inspectorApi.getBoardCode();
    boardPath.value = data.path || "case2_part_inspector.py";
    boardCode.value = data.code || "";
  } catch {
    // 忽略源码读取异常
  }
}

async function fetchModelInfo() {
  try {
    const data = await inspectorApi.getModelInfo();
    if (data && (data.dataset || data.kmodel)) {
      modelInfo.value = data;
    }
  } catch {
    // 静默忽略未构建模型报告的场景
  }
}

async function refreshAll() {
  if (socketClient && wsStatus.value === "connected") {
    socketClient.requestSync();
    return;
  }
  await Promise.all([fetchRecords(), fetchStreamStatus()]);
}

function toggleWsSync() {
  livePolling.value = !livePolling.value;
  if (!socketClient) return;
  if (livePolling.value) {
    socketClient.resume();
  } else {
    socketClient.pause();
  }
}

async function toggleStream() {
  const wasRunning = !!streamStatus.value.running;
  try {
    const res = wasRunning
      ? await inspectorApi.stopStream()
      : await inspectorApi.startStream(selectedPort.value || "COM9");
    await fetchStreamStatus();
    if (res && res.ok === false) {
      pushToast("warning", res.message || "连接开发板失败");
    } else {
      pushToast("success", res?.message || (wasRunning ? "已断开串口连接" : `已连接 ${selectedPort.value}`));
    }
  } catch (err) {
    pushToast("error", `串口操作失败: ${err?.message || "网络异常"}`);
  }
}

async function clearAllRecords() {
  try {
    await inspectorApi.clearAll();
    await fetchRecords();
    pushToast("success", "已清空全部检测记录");
  } catch (err) {
    pushToast("error", `清空记录失败: ${err?.message || "请求失败"}`);
  }
}

onMounted(async () => {
  await Promise.all([fetchRecords(), fetchStreamStatus(), fetchBoardCode(), fetchModelInfo()]);
  socketClient = createInspectorSocket({
    onSnapshot: handleWsSnapshot,
    onStatusChange: (status) => {
      wsStatus.value = status;
    },
  });
});

onBeforeUnmount(() => {
  if (socketClient) {
    socketClient.close();
    socketClient = null;
  }
});
</script>
