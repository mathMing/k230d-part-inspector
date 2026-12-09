<template>
  <div class="ws-root">
    <!-- 顶部仪器标题栏 -->
    <header class="ws-titlebar">
      <div class="ws-brand">
        <span class="ws-badge mono">DNK230D</span>
        <span class="ws-title">零件几何特征视觉质检终端</span>
        <span class="ws-subtitle mono">CanMV · GC2093 1280×960</span>
      </div>

      <div class="ws-cmd-group">
        <n-button size="tiny" quaternary @click="$emit('toggle-poll')">
          <span
            class="dot"
            :style="{
              background: !livePolling
                ? '#9ca3af'
                : wsStatus === 'connected'
                ? '#16a34a'
                : '#d97706'
            }"
          />
          {{ !livePolling ? "推送已暂停" : wsStatus === "connected" ? "WebSocket 已连接" : "WebSocket 连接中" }}
        </n-button>
        <div class="v-sep" />
        <n-select
          :value="selectedPort"
          :options="portOptions"
          size="tiny"
          filterable
          tag
          :disabled="streamStatus.running"
          style="width: 96px"
          @update:value="$emit('update:selectedPort', $event)"
          @update:show="(show) => show && $emit('refresh-ports')"
        />
        <n-button
          size="tiny"
          :type="streamStatus.running ? 'success' : 'primary'"
          @click="$emit('toggle-stream')"
        >
          {{ streamStatus.running ? `断开 (${streamStatus.rx_count})` : `连接 (${selectedPort})` }}
        </n-button>
        <n-button size="tiny" @click="openLanModal">
          局域网扫码
        </n-button>
        <n-popconfirm positive-text="确认清空" negative-text="取消" @positive-click="$emit('clear-all')">
          <template #trigger>
            <n-button size="tiny">清空记录</n-button>
          </template>
          确认清空全部历史台账与留证图像？此操作不可恢复。
        </n-popconfirm>
      </div>
    </header>

    <!-- 主体：左侧精简导航 + 右侧工作区 -->
    <div class="ws-body">
      <aside class="ws-sidebar" aria-label="功能导航">
        <button
          v-for="item in navItems"
          :key="item.key"
          class="nav-btn"
          :class="{ active: activeTab === item.key }"
          :title="item.fullLabel"
          @click="$emit('update:activeTab', item.key)"
        >
          <span class="nav-icon" v-html="item.svg" />
          <span class="nav-label">{{ item.shortLabel }}</span>
        </button>
      </aside>

      <main class="ws-workspace">
        <slot />
      </main>
    </div>

    <!-- 局域网手机扫码看板弹窗 -->
    <n-modal v-model:show="lanModalOpen" preset="card" title="局域网手机实时看板 (Wi-Fi / ZeroTier)" style="width: 540px; max-width: 95vw">
      <div v-if="lanLoading" class="lan-loading">正在探测本机局域网接口...</div>
      <div v-else class="lan-modal-body">
        <div class="lan-qr-grid">
          <div v-for="item in qrCards" :key="item.url" class="lan-qr-card">
            <div class="lan-card-head">
              <span class="lan-kind" :class="item.kind">{{ item.label }}</span>
            </div>
            <img v-if="item.qrDataUrl" :src="item.qrDataUrl" alt="LAN QR Code" class="lan-qr-img" />
            <div class="lan-url mono">{{ item.url }}</div>
            <n-button size="tiny" type="primary" secondary @click="copyUrl(item.url)">复制网址</n-button>
          </div>
        </div>
        <div v-if="lanInfo?.firewall_hint" class="lan-hint">
          {{ lanInfo.firewall_hint }}
        </div>
      </div>
    </n-modal>

    <!-- 底部状态栏 -->
    <footer class="ws-statusbar">
      <div class="sb-left">
        <span class="sb-item">
          <span class="dot" :style="{ background: streamStatus.running ? '#16a34a' : '#9ca3af' }" />
          {{ streamStatus.running ? `${selectedPort} 已连接` : `${selectedPort} 未连接` }}
        </span>
        <span class="sb-sep">·</span>
        <span class="sb-item">算法：Canny + Blob + LSD</span>
        <span class="sb-sep">·</span>
        <span class="sb-item">已存档 {{ recordCount }} 件</span>
      </div>
      <div class="sb-right">
        <span class="sb-item">最近状态：{{ lastCode }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-item">DNK230D CanMV</span>
      </div>
    </footer>
  </div>
</template>

<script setup>
import { ref, watch } from "vue";
import { useMessage } from "naive-ui";
import QRCode from "qrcode";
import { inspectorApi } from "../api/inspector";

const props = defineProps({
  activeTab: { type: String, required: true },
  livePolling: { type: Boolean, required: true },
  wsStatus: { type: String, default: "connecting" },
  streamStatus: { type: Object, required: true },
  recordCount: { type: Number, default: 0 },
  lastCode: { type: String, default: "--" },
  selectedPort: { type: String, default: "COM9" },
  portOptions: { type: Array, default: () => [] },
  toast: { type: Object, default: null }
});

defineEmits(["update:activeTab", "toggle-poll", "toggle-stream", "clear-all", "update:selectedPort", "refresh-ports"]);

const message = useMessage();
const lanModalOpen = ref(false);
const lanLoading = ref(false);
const lanInfo = ref(null);
const qrCards = ref([]);

async function openLanModal() {
  lanModalOpen.value = true;
  lanLoading.value = true;
  try {
    const info = await inspectorApi.getLanInfo();
    lanInfo.value = info;
    const candidates = (info?.urls || []).filter((u) => u.kind !== "local");
    const list = candidates.length ? candidates : (info?.urls || []);
    const built = [];
    for (const item of list.slice(0, 2)) {
      let qrDataUrl = "";
      try {
        qrDataUrl = await QRCode.toDataURL(item.url, {
          width: 196,
          margin: 1,
          color: { dark: "#0f172a", light: "#ffffff" },
        });
      } catch {
        qrDataUrl = "";
      }
      built.push({ ...item, qrDataUrl });
    }
    qrCards.value = built;
  } catch (err) {
    message.error("获取局域网地址失败: " + (err?.message || "网络异常"));
  } finally {
    lanLoading.value = false;
  }
}

async function copyUrl(url) {
  try {
    await navigator.clipboard.writeText(url);
    message.success("已复制: " + url);
  } catch {
    message.info(url);
  }
}

watch(
  () => props.toast?.id,
  () => {
    if (props.toast?.text) {
      const fn = message[props.toast.type || "info"] || message.info;
      fn(props.toast.text);
    }
  }
);

const navItems = [
  {
    key: "live",
    shortLabel: "检测台",
    fullLabel: "实时视觉检测台",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="4" width="18" height="14" rx="2"/><circle cx="12" cy="11" r="3"/><path d="M8 21h8"/></svg>'
  },
  {
    key: "analytics",
    shortLabel: "统计",
    fullLabel: "SPC 统计与台账",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M3 3v18h18"/><path d="M7 14l4-4 4 3 5-6"/></svg>'
  },
  {
    key: "gallery",
    shortLabel: "图库",
    fullLabel: "检测样本图库",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5L5 20"/></svg>'
  },
  {
    key: "eval",
    shortLabel: "评测",
    fullLabel: "样本准确率评测",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>'
  },
  {
    key: "architecture",
    shortLabel: "工程",
    fullLabel: "工程架构与板端源码",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>'
  }
];
</script>

<style scoped>
.ws-root {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  background: #edf2f9;
  color: #0f172a;
}

.ws-titlebar {
  height: 40px;
  flex-shrink: 0;
  background: #ffffff;
  border-bottom: 1px solid #d5dfee;
  border-top: 2px solid #1d4ed8;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 14px;
  gap: 12px;
}

.ws-brand {
  display: flex;
  align-items: center;
  gap: 10px;
}

.ws-badge {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #1d4ed8;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  padding: 1px 6px;
  border-radius: 2px;
}

.ws-title {
  font-size: 14.5px;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: 0.01em;
}

.ws-subtitle {
  font-size: 12px;
  font-weight: 500;
  color: #475569;
}

.ws-cmd-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.v-sep {
  width: 1px;
  height: 14px;
  background: #d5dfee;
}

.ws-body {
  flex: 1;
  min-height: 0;
  display: flex;
}

.ws-sidebar {
  width: 56px;
  flex-shrink: 0;
  background: #f4f7fc;
  border-right: 1px solid #d5dfee;
  display: flex;
  flex-direction: column;
  padding: 6px 0;
  gap: 2px;
}

.nav-btn {
  position: relative;
  background: transparent;
  border: none;
  border-left: 2px solid transparent;
  color: #475569;
  font-weight: 600;
  padding: 10px 4px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  transition: color 0.12s ease, background 0.12s ease;
}

.nav-btn:hover {
  color: #1e293b;
  background: #e8effa;
}

.nav-btn.active {
  color: #1d4ed8;
  background: #ffffff;
  border-left-color: #1d4ed8;
  font-weight: 600;
}

.nav-label {
  font-size: 12px;
  line-height: 1.1;
}

.ws-workspace {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  background: #edf2f9;
}

.ws-statusbar {
  height: 26px;
  flex-shrink: 0;
  background: #ffffff;
  border-top: 1px solid #d5dfee;
  padding: 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 500;
  color: #334155;
  font-variant-numeric: tabular-nums;
}

.sb-left,
.sb-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.sb-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.sb-sep {
  color: #cbd5e1;
}

.dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.lan-loading {
  padding: 20px;
  text-align: center;
  color: #475569;
  font-size: 13px;
}

.lan-modal-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lan-qr-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
}

.lan-qr-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 12px;
  background: #f4f7fc;
  border: 1px solid #d5dfee;
  border-radius: 2px;
}

.lan-card-head {
  font-size: 12px;
  font-weight: 700;
  color: #1e293b;
}

.lan-kind.lan { color: #1d4ed8; }
.lan-kind.vpn { color: #0369a1; }

.lan-qr-img {
  width: 176px;
  height: 176px;
  border: 1px solid #cbd7ea;
  background: #ffffff;
  padding: 4px;
}

.lan-url {
  font-size: 12px;
  color: #0f172a;
  word-break: break-all;
  text-align: center;
}

.lan-hint {
  font-size: 12px;
  color: #475569;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  padding: 8px 10px;
  border-radius: 2px;
}

@media (max-width: 900px) {
  .ws-titlebar {
    height: auto;
    flex-wrap: wrap;
    padding: 6px 10px;
  }
  .ws-subtitle { display: none; }
  .ws-cmd-group { flex-wrap: wrap; }
  .ws-body { flex-direction: column; }
  .ws-sidebar {
    width: 100%;
    flex-direction: row;
    border-right: none;
    border-bottom: 1px solid #d5dfee;
    padding: 2px 6px;
    overflow-x: auto;
  }
  .nav-btn {
    flex-direction: row;
    padding: 6px 10px;
    border-left: none;
    border-bottom: 2px solid transparent;
  }
  .nav-btn.active {
    border-left-color: transparent;
    border-bottom-color: #1d4ed8;
  }
}
</style>
