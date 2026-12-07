<template>
  <n-config-provider :theme="darkTheme" :theme-overrides="themeOverrides">
    <n-message-provider>
      <div class="app-shell">
        <header class="topbar">
          <div class="brand">
            <span class="brand-badge mono">DNK230D</span>
            <h1>零件几何特征质检终端</h1>
          </div>

          <nav class="tabs">
            <button
              v-for="t in tabs"
              :key="t.key"
              class="tab-btn"
              :class="{ active: activeTab === t.key }"
              @click="activeTab = t.key"
            >
              {{ t.label }}
            </button>
          </nav>

          <div class="topbar-actions">
            <n-button size="small" @click="toggleLivePoll">
              <span class="dot" :style="{ background: livePolling ? '#2ea043' : '#8b93a6' }" />
              {{ livePolling ? "实时更新: 开 (2s)" : "实时更新: 暂停" }}
            </n-button>
            <n-button size="small" :type="streamStatus.running ? 'success' : 'primary'" @click="toggleStream">
              {{ streamStatus.running ? `停止回传 (已收 ${streamStatus.rx_count} 张)` : "连接 K230D 实时回传本机" }}
            </n-button>
            <n-button size="small" @click="clearAll">清空重新演示</n-button>
          </div>
        </header>

        <main class="container">
          <LiveBench
            v-show="activeTab === 'live'"
            :records="records"
            v-model:voice-alert-enabled="voiceAlertEnabled"
            @archived="loadRecords"
            @calibrated="onCalibrated"
          />
          <AnalyticsLedger
            v-if="activeTab === 'analytics'"
            :records="records"
            @reload="loadRecords"
          />
          <EvidenceGallery
            v-if="activeTab === 'gallery'"
            :records="records"
          />
          <F21Evaluator
            v-if="activeTab === 'eval'"
            :template-state="sharedTemplate"
            :tol="sharedTol"
          />
          <ArchAndSource
            v-if="activeTab === 'architecture'"
            :board-path="boardPath"
            :board-code="boardCode"
          />
        </main>
      </div>
    </n-message-provider>
  </n-config-provider>
</template>

<script setup>
import { ref, reactive, onMounted, onUnmounted } from "vue";
import { darkTheme } from "naive-ui";
import LiveBench from "./components/LiveBench.vue";
import AnalyticsLedger from "./components/AnalyticsLedger.vue";
import EvidenceGallery from "./components/EvidenceGallery.vue";
import F21Evaluator from "./components/F21Evaluator.vue";
import ArchAndSource from "./components/ArchAndSource.vue";

const themeOverrides = {
  common: {
    bodyColor: "#121418",
    cardColor: "#191c22",
    modalColor: "#191c22",
    popoverColor: "#20242c",
    tableColor: "#191c22",
    borderColor: "#2a2f3a",
    primaryColor: "#2b7de9",
    primaryColorHover: "#3b8bf5",
    primaryColorPressed: "#2368c4",
    successColor: "#2ea043",
    errorColor: "#da3633",
    warningColor: "#d29922",
    borderRadius: "4px",
    borderRadiusSmall: "3px"
  }
};

const tabs = [
  { key: "live", label: "实时质检演示台" },
  { key: "analytics", label: "产线统计与台账" },
  { key: "gallery", label: "留证画廊" },
  { key: "eval", label: "F2-1 准确率评测" },
  { key: "architecture", label: "系统架构与源码" }
];

const activeTab = ref("live");
const records = ref([]);
const livePolling = ref(true);
const voiceAlertEnabled = ref(true);
const streamStatus = reactive({ running: false, rx_count: 0 });
const boardPath = ref("case2_part_inspector.py");
const boardCode = ref("");

const sharedTemplate = ref(null);
const sharedTol = reactive({ areaRatio: 0.12, perimRatio: 0.15, circDiff: 0.18, aspectDiff: 0.20, segDiff: 1 });

let lastVoiceTs = 0;
let pollTimer = null;

function triggerVoice(text) {
  if (!voiceAlertEnabled.value) return;
  const now = Date.now();
  if (now - lastVoiceTs < 8000) return;
  lastVoiceTs = now;
  try {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "zh-CN";
      window.speechSynthesis.speak(u);
    }
  } catch {}
}

async function loadRecords() {
  try {
    const r = await fetch("/api/records");
    const data = await r.json();
    const list = data.records || [];
    if (list.length !== records.value.length) {
      records.value = list;
      if (list.length >= 3 && list.slice(-3).every((x) => x.status === "NG")) {
        triggerVoice("警告，连续检测到 3 件不合格，请检查来料");
      }
    }
  } catch {}
}

async function loadBoardCode() {
  try {
    const r = await fetch("/api/board-code");
    const data = await r.json();
    boardPath.value = data.path || "case2_part_inspector.py";
    boardCode.value = data.code || "";
  } catch {}
}

async function refreshStreamStatus() {
  try {
    const r = await fetch("/api/stream-status");
    const st = await r.json();
    streamStatus.running = !!st.running;
    streamStatus.rx_count = st.rx_count || 0;
  } catch {}
}

async function toggleStream() {
  if (!streamStatus.running) {
    await fetch("/api/stream-start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ port: "COM9" })
    });
  } else {
    await fetch("/api/stream-stop", { method: "POST" });
  }
  await refreshStreamStatus();
}

async function clearAll() {
  const r = await fetch("/api/clear-all", { method: "POST" });
  const out = await r.json();
  if (out.ok) {
    records.value = [];
    await refreshStreamStatus();
  }
}

function toggleLivePoll() {
  livePolling.value = !livePolling.value;
}

function onCalibrated(tpl) {
  sharedTemplate.value = tpl;
}

onMounted(async () => {
  await Promise.all([loadRecords(), loadBoardCode(), refreshStreamStatus()]);
  pollTimer = setInterval(async () => {
    if (livePolling.value) {
      await loadRecords();
      await loadBoardCode();
    }
    await refreshStreamStatus();
  }, 2000);
});

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer);
});
</script>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 0 16px;
  height: 46px;
  background: #171a20;
  border-bottom: 1px solid #2a2f3a;
  position: sticky;
  top: 0;
  z-index: 30;
  overflow-x: auto;
}
.brand { display: flex; align-items: center; gap: 9px; flex-shrink: 0; }
.brand-badge { background: #22262f; border: 1px solid #3c4353; color: #cbd5e1; padding: 2px 7px; border-radius: 3px; font-size: 11px; font-weight: 700; letter-spacing: 0.5px; }
.brand h1 { font-size: 13.5px; font-weight: 600; margin: 0; color: #f0f4fa; white-space: nowrap; }
.tabs { display: flex; gap: 2px; height: 46px; align-items: stretch; flex-shrink: 0; }
.tab-btn { background: transparent; color: #8b93a6; border: none; border-bottom: 2px solid transparent; padding: 0 12px; cursor: pointer; font-size: 12.5px; font-weight: 500; white-space: nowrap; transition: color 0.12s ease, background 0.12s ease; }
.tab-btn:hover { color: #e6eaf2; background: rgba(255, 255, 255, 0.03); }
.tab-btn.active { color: #ffffff; border-bottom-color: #2b7de9; background: rgba(43, 125, 233, 0.1); }
.topbar-actions { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 5px; }
.container { max-width: 1440px; margin: 0 auto; padding: 12px 16px 24px; }
</style>
