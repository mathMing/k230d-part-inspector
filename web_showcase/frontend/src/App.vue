<template>
  <n-config-provider :theme="darkTheme" :theme-overrides="themeOverrides">
    <n-message-provider>
      <WorkstationShell
        v-model:activeTab="activeTab"
        :live-polling="livePolling"
        :stream-status="streamStatus"
        :record-count="records.length"
        :last-code="lastCode"
        @toggle-poll="livePolling = !livePolling"
        @toggle-stream="toggleStream"
        @clear-all="clearAllRecords"
      >
        <LiveBenchView
          v-show="activeTab === 'live'"
          :records="records"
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
import { NConfigProvider, NMessageProvider, darkTheme } from "naive-ui";
import { inspectorApi } from "./api/inspector";
import WorkstationShell from "./layouts/WorkstationShell.vue";
import LiveBenchView from "./views/LiveBenchView.vue";
import AnalyticsView from "./views/AnalyticsView.vue";
import GalleryView from "./views/GalleryView.vue";
import EvalView from "./views/EvalView.vue";
import SystemView from "./views/SystemView.vue";

const themeOverrides = {
  common: {
    bodyColor: "#121418",
    cardColor: "#181b21",
    modalColor: "#181b21",
    popoverColor: "#1d2128",
    tableColor: "#181b21",
    borderColor: "#2b303a",
    primaryColor: "#2b7de9",
    primaryColorHover: "#4090f5",
    primaryColorPressed: "#1d66c7",
    borderRadius: "2px",
    borderRadiusSmall: "2px",
    fontFamily: '"Microsoft YaHei UI", "PingFang SC", "Noto Sans SC", "Segoe UI", system-ui, sans-serif',
    fontFamilyMono: '"Cascadia Mono", "JetBrains Mono", "Consolas", monospace',
  },
  DataTable: {
    thColor: "#15181e",
    tdColor: "#181b21",
    tdColorHover: "#1f242d",
    borderColor: "#2b303a",
    thTextColor: "#8b949e",
    tdTextColor: "#d0d7de",
  },
  Message: {
    color: "#1c2128",
    colorSuccess: "#1c2128",
    colorInfo: "#1c2128",
    colorWarning: "#1c2128",
    colorError: "#1c2128",
    textColor: "#e6edf3",
    textColorSuccess: "#e6edf3",
    textColorInfo: "#e6edf3",
    textColorWarning: "#e6edf3",
    textColorError: "#e6edf3",
    borderRadius: "2px",
  },
  Button: {
    heightTiny: "26px",
    heightSmall: "30px",
    fontSizeTiny: "12.5px",
    fontSizeSmall: "13px",
    paddingTiny: "0 11px",
    paddingSmall: "0 14px",
    borderRadiusTiny: "3px",
    borderRadiusSmall: "3px",
    fontWeight: "500",
    color: "#21262d",
    colorHover: "#2a313c",
    colorPressed: "#191d24",
    border: "1px solid #38404d",
    borderHover: "1px solid #58a6ff",
    textColor: "#e6edf3",
    textColorHover: "#ffffff",
  },
};

const activeTab = ref("live");
const livePolling = ref(true);
const voiceAlertEnabled = ref(false);
const records = ref([]);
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
let pollTimer = null;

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

async function fetchRecords() {
  try {
    const data = await inspectorApi.getRecords();
    records.value = data.records || [];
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
  } catch {
    // 轮询容错
  }
}

async function fetchStreamStatus() {
  try {
    const st = await inspectorApi.getStreamStatus();
    streamStatus.value = st;
  } catch {
    // 忽略串口状态轮询异常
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
  await Promise.all([fetchRecords(), fetchStreamStatus()]);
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
  await Promise.all([refreshAll(), fetchBoardCode()]);
  pollTimer = setInterval(() => {
    if (livePolling.value) {
      fetchRecords();
      fetchStreamStatus();
    }
  }, 2000);
});

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer);
});
</script>
