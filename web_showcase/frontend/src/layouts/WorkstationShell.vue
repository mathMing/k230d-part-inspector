<template>
  <div class="ws-root">
    <!-- 顶部 38px 工业桌面软件命令栏 -->
    <header class="ws-titlebar">
      <div class="ws-brand">
        <span class="ws-logo mono">VM·K230D</span>
        <span class="ws-title">零件几何特征视觉质检工作站</span>
        <span class="ws-ver mono">v2.4</span>
      </div>

      <div class="ws-cmd-group">
        <n-button size="tiny" quaternary @click="$emit('toggle-poll')">
          <span
            class="dot"
            :class="{ 'led-on': livePolling }"
            :style="{ background: livePolling ? '#2ea043' : '#6e7681', color: livePolling ? '#2ea043' : 'transparent' }"
          />
          {{ livePolling ? "轮询 2s" : "已暂停" }}
        </n-button>
        <div class="v-sep" />
        <n-button
          size="tiny"
          :type="streamStatus.running ? 'success' : 'primary'"
          @click="$emit('toggle-stream')"
        >
          {{ streamStatus.running ? `停止回传 (${streamStatus.rx_count})` : "连接 K230D (COM9)" }}
        </n-button>
        <n-button size="tiny" @click="$emit('clear-all')">清空重新演示</n-button>
      </div>
    </header>

    <!-- 中间主体：左侧垂直 Activity Bar + 右侧主工作区 -->
    <div class="ws-body">
      <aside class="ws-activitybar" aria-label="工作区导航">
        <button
          v-for="item in navItems"
          :key="item.key"
          class="act-btn"
          :class="{ active: activeTab === item.key }"
          :title="item.fullLabel"
          @click="$emit('update:activeTab', item.key)"
        >
          <span class="act-icon" v-html="item.svg" />
          <span class="act-label">{{ item.shortLabel }}</span>
        </button>
      </aside>

      <main class="ws-workspace">
        <slot />
      </main>
    </div>

    <!-- 底部 24px 全局状态栏 -->
    <footer class="ws-statusbar mono">
      <div class="sb-left">
        <span class="sb-item">
          <span
            class="dot"
            :class="{ 'led-on': streamStatus.running }"
            :style="{ background: streamStatus.running ? '#2ea043' : '#8b93a6', color: streamStatus.running ? '#2ea043' : 'transparent' }"
          />
          {{ streamStatus.running ? "COM9 在线回传" : "COM9 待机" }}
        </span>
        <span class="sb-sep">|</span>
        <span class="sb-item">引擎: Canny + Blob + LSD</span>
        <span class="sb-sep">|</span>
        <span class="sb-item">存档: {{ recordCount }} 件</span>
      </div>
      <div class="sb-right">
        <span class="sb-item">最新号: {{ lastCode }}</span>
        <span class="sb-sep">|</span>
        <span class="sb-item">DNK230D CanMV</span>
      </div>
    </footer>
  </div>
</template>

<script setup>
defineProps({
  activeTab: { type: String, required: true },
  livePolling: { type: Boolean, required: true },
  streamStatus: { type: Object, required: true },
  recordCount: { type: Number, default: 0 },
  lastCode: { type: String, default: "--" }
});

defineEmits(["update:activeTab", "toggle-poll", "toggle-stream", "clear-all"]);

const navItems = [
  {
    key: "live",
    shortLabel: "检测台",
    fullLabel: "实时质检演示台",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="14" rx="1"/><circle cx="12" cy="11" r="3"/><path d="M8 21h8"/></svg>'
  },
  {
    key: "analytics",
    shortLabel: "SPC",
    fullLabel: "产线统计与台账",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 3v18h18"/><path d="M7 14l4-4 4 3 5-6"/></svg>'
  },
  {
    key: "gallery",
    shortLabel: "图库",
    fullLabel: "留证画廊",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="1"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M21 15l-5-5L5 20"/></svg>'
  },
  {
    key: "eval",
    shortLabel: "评测",
    fullLabel: "F2-1 准确率评测",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>'
  },
  {
    key: "architecture",
    shortLabel: "工程",
    fullLabel: "系统架构与源码",
    svg: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>'
  }
];
</script>

<style scoped>
.ws-root {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
  background: #121418;
}

.ws-titlebar {
  height: 40px;
  flex-shrink: 0;
  background: linear-gradient(180deg, #212630 0%, #171a21 100%);
  border-bottom: 1px solid #2b303a;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.07), 0 1px 4px rgba(0, 0, 0, 0.45);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  gap: 12px;
}

.ws-brand {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ws-logo {
  font-size: 11px;
  font-weight: 700;
  color: #cbd5e1;
  background: #242933;
  border: 1px solid #383f4d;
  padding: 1px 6px;
  border-radius: 2px;
}

.ws-title {
  font-size: 13.5px;
  font-weight: 600;
  letter-spacing: 0.2px;
  color: #eef2f8;
}

.ws-ver {
  font-size: 11.5px;
  color: #8c96ab;
}

.ws-cmd-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.v-sep {
  width: 1px;
  height: 16px;
  background: #2e3440;
}

.ws-body {
  flex: 1;
  min-height: 0;
  display: flex;
}

.ws-activitybar {
  width: 58px;
  flex-shrink: 0;
  background: linear-gradient(90deg, #171a21 0%, #13161b 100%);
  border-right: 1px solid #2b303a;
  display: flex;
  flex-direction: column;
  padding-top: 6px;
}

.act-btn {
  background: transparent;
  border: none;
  border-left: 2px solid transparent;
  color: #7c8599;
  padding: 10px 4px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  transition: color 0.12s ease, background 0.12s ease;
}

.act-btn:hover {
  color: #e2e6ee;
  background: rgba(255, 255, 255, 0.04);
}

.act-btn.active {
  color: #ffffff;
  border-left-color: #3b82f6;
  background: linear-gradient(90deg, rgba(43, 125, 233, 0.18) 0%, rgba(31, 36, 45, 0.92) 100%);
}

.act-label {
  font-size: 11.5px;
  font-weight: 500;
  line-height: 1.1;
}

.ws-workspace {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  background: #121418;
}

.ws-statusbar {
  height: 24px;
  flex-shrink: 0;
  background: #181b21;
  border-top: 1px solid #2b303a;
  padding: 0 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  color: #9aa4b8;
}

.sb-left, .sb-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.sb-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.sb-sep {
  color: #363c48;
}

.dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.dot.led-on {
  box-shadow: 0 0 7px currentColor;
}
</style>
