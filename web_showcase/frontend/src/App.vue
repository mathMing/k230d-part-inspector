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
        @toggle-poll="toggleWsSync"
        @toggle-stream="toggleStream"
        @clear-all="clearAllRecords"
      >
        <LiveBenchView
          v-show="activeTab === 'live'"
          :records="records"
          :preview-frame="previewFrame"
          :voice-alert-enabled="voiceAlertEnabled"
          @archived="refreshAll"
          @update:voice-alert-enabled="voiceAlertEnabled = $event"
          @calibrated="syncTemplateState"
        />
        <AnalyticsView
          v-if="activeTab === 'analytics'"
          :records="records"
          @reload="refreshAll"
        />
        <GalleryView
          v-if="activeTab === 'gallery'"
          :records="records"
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
        />
      </WorkstationShell>
    </n-message-provider>
  </n-config-provider>
</template>

<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { NConfigProvider, NMessageProvider } from "naive-ui";
import { inspectorApi } from "./api/inspector";
import { createInspectorSocket } from "./api/wsClient";
import WorkstationShell from "./layouts/WorkstationShell.vue";
import LiveBenchView from "./views/LiveBenchView.vue";
import AnalyticsView from "./views/AnalyticsView.vue";
import GalleryView from "./views/GalleryView.vue";
import EvalView from "./views/EvalView.vue";
import SystemView from "./views/SystemView.vue";

const themeOverrides = {
  common: {
    bodyColor: "#f3f5f8",
    cardColor: "#ffffff",
    modalColor: "#ffffff",
    popoverColor: "#ffffff",
    tableColor: "#ffffff",
    borderColor: "#dfe3ea",
    primaryColor: "#1d4ed8",
    primaryColorHover: "#1e40af",
    primaryColorPressed: "#1e3a8a",
    successColor: "#15803d",
    errorColor: "#dc2626",
    warningColor: "#b45309",
    textColorBase: "#111827",
    textColor1: "#111827",
    textColor2: "#374151",
    textColor3: "#6b7280",
    borderRadius: "4px",
    borderRadiusSmall: "4px",
    fontFamily: '"Microsoft YaHei UI", "PingFang SC", "Segoe UI", system-ui, sans-serif',
    fontFamilyMono: '"Cascadia Mono", "Consolas", monospace',
  },
  DataTable: {
    thColor: "#f8fafc",
    tdColor: "#ffffff",
    tdColorHover: "#f1f5f9",
    borderColor: "#e5e7eb",
    thTextColor: "#374151",
    tdTextColor: "#111827",
    thFontWeight: "600",
  },
  Message: {
    color: "#ffffff",
    colorSuccess: "#ffffff",
    colorInfo: "#ffffff",
    colorWarning: "#ffffff",
    colorError: "#ffffff",
    textColor: "#111827",
    textColorSuccess: "#111827",
    textColorInfo: "#111827",
    textColorWarning: "#111827",
    textColorError: "#111827",
    boxShadow: "0 4px 12px rgba(15, 23, 42, 0.12)",
    borderRadius: "4px",
  },
  Button: {
    heightTiny: "28px",
    heightSmall: "32px",
    fontSizeTiny: "12.5px",
    fontSizeSmall: "13px",
    paddingTiny: "0 11px",
    paddingSmall: "0 14px",
    borderRadiusTiny: "4px",
    borderRadiusSmall: "4px",
    fontWeight: "500",
    color: "#ffffff",
    colorHover: "#f8fafc",
    colorPressed: "#f1f5f9",
    border: "1px solid #d0d5dd",
    borderHover: "1px solid #98a2b3",
    textColor: "#1f2937",
    textColorHover: "#111827",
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
const lastCode = ref("INIT");
const streamStatus = ref({
  running: false,
  port: "COM9",
  has_frame: false,
  last_verdict: null,
});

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
  perimRatio: 0.14,
  circDiff: 0.12,
  aspectDiff: 0.14,
  segDiff: 2,
});

let lastSpokenId = null;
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

function applyRecords(list) {
  records.value = list || [];
  if (records.value.length) {
    const top = records.value[0];
    lastCode.value = `${top.status}:${top.reason || "PASS"}`;
    if (top.status !== "OK" && top.id !== lastSpokenId) {
      lastSpokenId = top.id;
      triggerVoiceAlert(top.reason);
    }
  } else {
    lastCode.value = "EMPTY";
  }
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
  try {
    if (streamStatus.value.running) {
      await inspectorApi.stopStream();
    } else {
      await inspectorApi.startStream(streamStatus.value.port || "COM9");
    }
    await fetchStreamStatus();
  } catch {
    // 忽略串口启停异常
  }
}

async function clearAllRecords() {
  try {
    await inspectorApi.clearAll();
    await fetchRecords();
  } catch {
    // 忽略清空异常
  }
}

onMounted(async () => {
  await Promise.all([fetchRecords(), fetchStreamStatus(), fetchBoardCode()]);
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
