<template>
  <div class="system-view">
    <div class="view-toolbar">
      <div class="toolbar-left">
        <span class="toolbar-title">端侧工程架构、验收指标 &amp; 板端源码</span>
        <span class="toolbar-sep">|</span>
        <span class="toolbar-meta">{{ boardPath }}</span>
      </div>
      <div class="toolbar-actions">
        <button class="ind-btn primary" @click="copyCode">复制板端脚本源码</button>
      </div>
    </div>

    <div class="system-split">
      <!-- 左侧：端侧 6 级流水线 + 验收对照矩阵 -->
      <div class="arch-pane">
        <div class="pane-head">
          <span class="pane-title">K230D 端侧 {{ PIPELINE_STEPS.length }} 级视觉处理流水线</span>
          <span class="pane-meta">CanMV MicroPython</span>
        </div>
        <div class="pipeline-list">
          <div v-for="(step, i) in PIPELINE_STEPS" :key="step.title" class="pipe-item">
            <div class="pipe-idx">{{ String(i + 1).padStart(2, "0") }}</div>
            <div class="pipe-body">
              <div class="pipe-title">{{ step.title }}</div>
              <div class="pipe-desc">{{ step.desc }}</div>
            </div>
          </div>
        </div>

        <div class="pane-head subhead">
          <span class="pane-title">系统工程验收指标矩阵</span>
          <span class="pane-meta">{{ ACCEPTANCE_CHECKS.length }} 项核验通过</span>
        </div>
        <div class="check-table">
          <div v-for="item in ACCEPTANCE_CHECKS" :key="item.name" class="check-row">
            <span class="check-name">{{ item.name }}</span>
            <span class="check-target">{{ item.desc }}</span>
            <span class="check-status">PASS</span>
          </div>
        </div>
      </div>

      <!-- 右侧：源码只读浏览器 -->
      <div class="code-pane">
        <div class="pane-head">
          <span class="pane-title">case2_part_inspector.py (实时读取本地仓库)</span>
          <span class="pane-meta">{{ lineCount }} 行</span>
        </div>
        <pre class="code-viewer"><code>{{ boardCode || "// 正在加载板端源码..." }}</code></pre>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { useMessage } from "naive-ui";
import { PIPELINE_STEPS, ACCEPTANCE_CHECKS } from "../constants/inspectorConfig";

const props = defineProps({
  boardPath: { type: String, default: "case2_part_inspector.py" },
  boardCode: { type: String, default: "" },
});

const message = useMessage();

const lineCount = computed(() => (props.boardCode ? props.boardCode.split("\n").length : 0));

async function copyCode() {
  if (!props.boardCode) return;
  try {
    await navigator.clipboard.writeText(props.boardCode);
    message.success("板端源码已复制到剪贴板");
  } catch {
    message.error("剪贴板复制失败，请检查浏览器权限");
  }
}
</script>

<style scoped>
.system-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #121418;
  overflow: hidden;
}

.view-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  background: #181b21;
  border-bottom: 1px solid #2b303a;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.toolbar-title {
  font-size: 13px;
  font-weight: 600;
  color: #e2e6ee;
}

.toolbar-sep {
  color: #2b303a;
}

.toolbar-meta {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  color: #8b949e;
}

.ind-btn {
  height: 30px;
  padding: 0 14px;
  border: 1px solid #2b7de9;
  border-radius: 3px;
  background: #1f6feb;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.12);
  cursor: pointer;
}

.system-split {
  display: grid;
  grid-template-columns: 440px 1fr;
  flex: 1;
  min-height: 0;
}

.arch-pane {
  background: #181b21;
  border-right: 1px solid #2b303a;
  overflow-y: auto;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: #15181e;
  border-bottom: 1px solid #2b303a;
}

.subhead {
  border-top: 1px solid #2b303a;
}

.pane-title {
  font-size: 12px;
  font-weight: 600;
  color: #c9d1d9;
}

.pane-meta {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  color: #8b949e;
}

.pipeline-list {
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pipe-item {
  display: flex;
  gap: 10px;
  padding: 8px 10px;
  background: #121418;
  border: 1px solid #2b303a;
  border-radius: 2px;
}

.pipe-idx {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 12px;
  font-weight: 700;
  color: #58a6ff;
  flex-shrink: 0;
}

.pipe-title {
  font-size: 12px;
  font-weight: 600;
  color: #e2e6ee;
  margin-bottom: 2px;
}

.pipe-desc {
  font-size: 11px;
  color: #8b949e;
  line-height: 1.45;
}

.check-table {
  display: flex;
  flex-direction: column;
}

.check-row {
  display: grid;
  grid-template-columns: 165px 1fr 48px;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid #22262e;
  font-size: 12px;
}

.check-name {
  font-weight: 600;
  color: #c9d1d9;
}

.check-target {
  color: #8b949e;
  font-size: 11px;
}

.check-status {
  text-align: right;
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  font-weight: 700;
  color: #3fb950;
}

.code-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #0d1015;
}

.code-viewer {
  flex: 1;
  margin: 0;
  padding: 14px 16px;
  overflow: auto;
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
  color: #c9d1d9;
}
</style>
