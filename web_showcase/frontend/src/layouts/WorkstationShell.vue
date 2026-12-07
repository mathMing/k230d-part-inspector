<template>
  <div class="ws-root">
    <!-- 顶部简洁工程标题栏 -->
    <header class="ws-titlebar">
      <div class="ws-brand">
        <span class="ws-title">K230D 零件视觉质检系统</span>
        <span class="ws-subtitle">端边协同几何检测与 SPC 台账</span>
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
        <n-button
          size="tiny"
          :type="streamStatus.running ? 'success' : 'primary'"
          @click="$emit('toggle-stream')"
        >
          {{ streamStatus.running ? `断开串口 (${streamStatus.rx_count})` : "连接开发板 (COM9)" }}
        </n-button>
        <n-button size="tiny" @click="$emit('clear-all')">清空记录</n-button>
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

    <!-- 底部状态栏 -->
    <footer class="ws-statusbar">
      <div class="sb-left">
        <span class="sb-item">
          <span class="dot" :style="{ background: streamStatus.running ? '#16a34a' : '#9ca3af' }" />
          {{ streamStatus.running ? "COM9 已连接" : "COM9 未连接" }}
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
defineProps({
  activeTab: { type: String, required: true },
  livePolling: { type: Boolean, required: true },
  wsStatus: { type: String, default: "connecting" },
  streamStatus: { type: Object, required: true },
  recordCount: { type: Number, default: 0 },
  lastCode: { type: String, default: "--" }
});

defineEmits(["update:activeTab", "toggle-poll", "toggle-stream", "clear-all"]);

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
  background: #f3f5f8;
  color: #111827;
}

.ws-titlebar {
  height: 44px;
  flex-shrink: 0;
  background: #ffffff;
  border-bottom: 1px solid #e2e5ea;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  gap: 12px;
}

.ws-brand {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.ws-title {
  font-size: 15px;
  font-weight: 600;
  color: #111827;
  letter-spacing: -0.01em;
}

.ws-subtitle {
  font-size: 12.5px;
  color: #6b7280;
}

.ws-cmd-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.v-sep {
  width: 1px;
  height: 16px;
  background: #e2e5ea;
}

.ws-body {
  flex: 1;
  min-height: 0;
  display: flex;
}

.ws-sidebar {
  width: 68px;
  flex-shrink: 0;
  background: #f8fafc;
  border-right: 1px solid #e2e5ea;
  display: flex;
  flex-direction: column;
  padding: 8px 6px;
  gap: 4px;
}

.nav-btn {
  background: transparent;
  border: none;
  border-radius: 6px;
  color: #4b5563;
  padding: 9px 4px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  transition: color 0.12s ease, background 0.12s ease;
}

.nav-btn:hover {
  color: #111827;
  background: #eef2f6;
}

.nav-btn.active {
  color: #1d4ed8;
  background: #e8f0fe;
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
  background: #f3f5f8;
}

.ws-statusbar {
  height: 26px;
  flex-shrink: 0;
  background: #ffffff;
  border-top: 1px solid #e2e5ea;
  padding: 0 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: #4b5563;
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
  width: 7px;
  height: 7px;
  border-radius: 50%;
}
</style>
