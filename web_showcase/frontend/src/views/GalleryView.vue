<template>
  <div class="gallery-view">
    <div class="view-toolbar">
      <div class="toolbar-left">
        <span class="toolbar-title">缺陷与检测样本取证图库</span>
        <span class="toolbar-sep">|</span>
        <span class="toolbar-meta">当前匹配 {{ filteredRecords.length }} 帧</span>
      </div>
      <div class="filter-group">
        <button
          v-for="opt in filters"
          :key="opt.value"
          class="filter-btn"
          :class="{ active: filter === opt.value }"
          @click="filter = opt.value"
        >
          {{ opt.label }}
        </button>
      </div>
    </div>

    <div v-if="!filteredRecords.length" class="empty-state">
      暂无符合条件的存档帧。请在“检测台”点击“存档到系统台账”或在“SPC 台账”载入演示数据。
    </div>

    <div v-else class="gallery-grid">
      <div
        v-for="(item, idx) in filteredRecords"
        :key="item.id || idx"
        class="frame-card"
        @click="openPreview(item)"
      >
        <div class="frame-thumb">
          <img v-if="item.image_url || item.image_data" :src="item.image_url || item.image_data" alt="样本图" />
          <div v-else class="no-img">NO IMAGE DATA</div>
          <span class="badge-status" :class="item.status === 'OK' ? 'ok' : 'ng'">
            {{ item.status || "NG" }}
          </span>
          <span class="badge-source">{{ item.source === "k230d" ? "K230D" : "WEB" }}</span>
        </div>
        <div class="frame-meta">
          <div class="meta-row">
            <span class="meta-reason">{{ item.reason || "PASS" }}</span>
            <span class="meta-time">{{ item.timestamp || "--" }}</span>
          </div>
          <div class="meta-nums">
            <span>面积 {{ item.area ?? "--" }}</span>
            <span>圆度 {{ Number(item.circularity || 0).toFixed(2) }}</span>
            <span>{{ Number(item.cycle_ms || 0).toFixed(1) }} ms</span>
          </div>
        </div>
      </div>
    </div>

    <n-modal v-model:show="previewOpen" preset="card" :title="previewTitle" style="width: 720px">
      <img v-if="previewSrc" :src="previewSrc" class="modal-img" alt="大图预览" />
    </n-modal>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import { NModal } from "naive-ui";

const props = defineProps({
  records: { type: Array, default: () => [] },
});

const filter = ref("ALL");
const previewOpen = ref(false);
const previewSrc = ref("");
const previewTitle = ref("");

const filters = [
  { label: "全部帧", value: "ALL" },
  { label: "仅 NG 缺陷", value: "NG" },
  { label: "仅 OK 良品", value: "OK" },
  { label: "K230D 板端", value: "k230d" },
];

const filteredRecords = computed(() => {
  if (filter.value === "ALL") return props.records;
  if (filter.value === "k230d") return props.records.filter((r) => r.source === "k230d");
  return props.records.filter((r) => r.status === filter.value);
});

function openPreview(item) {
  if (!item.image_url && !item.image_data) return;
  previewSrc.value = item.image_url || item.image_data;
  previewTitle.value = `${item.timestamp || ""} · ${item.status} [${item.reason || "PASS"}]`;
  previewOpen.value = true;
}
</script>

<style scoped>
.gallery-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #121418;
  overflow-y: auto;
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

.filter-group {
  display: flex;
  gap: 6px;
}

.filter-btn {
  height: 30px;
  padding: 0 13px;
  border: 1px solid #38404d;
  border-radius: 3px;
  background: #21262d;
  color: #b1bac4;
  font-size: 12.5px;
  font-weight: 500;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
  cursor: pointer;
}

.filter-btn.active {
  background: #1f6feb;
  border-color: #2b7de9;
  color: #ffffff;
}

.empty-state {
  padding: 48px 24px;
  text-align: center;
  color: #8b949e;
  font-size: 13px;
}

.gallery-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
  padding: 16px;
}

.frame-card {
  background: #181b21;
  border: 1px solid #2b303a;
  border-radius: 2px;
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.15s;
}

.frame-card:hover {
  border-color: #58a6ff;
}

.frame-thumb {
  position: relative;
  height: 150px;
  background: #0d1015;
  display: flex;
  align-items: center;
  justify-content: center;
}

.frame-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.no-img {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  color: #484f58;
}

.badge-status {
  position: absolute;
  top: 6px;
  left: 6px;
  padding: 2px 6px;
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  font-weight: 700;
  border-radius: 2px;
  color: #ffffff;
}

.badge-status.ok {
  background: #238636;
}

.badge-status.ng {
  background: #da3633;
}

.badge-source {
  position: absolute;
  top: 6px;
  right: 6px;
  padding: 2px 6px;
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 10px;
  background: rgba(18, 20, 24, 0.85);
  border: 1px solid #30363d;
  color: #c9d1d9;
  border-radius: 2px;
}

.frame-meta {
  padding: 8px 10px;
  border-top: 1px solid #2b303a;
}

.meta-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}

.meta-reason {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 12px;
  font-weight: 600;
  color: #e2e6ee;
}

.meta-time {
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 10px;
  color: #8b949e;
}

.meta-nums {
  display: flex;
  justify-content: space-between;
  font-family: "JetBrains Mono", Consolas, monospace;
  font-size: 11px;
  color: #8b949e;
}

.modal-img {
  width: 100%;
  border-radius: 2px;
  border: 1px solid #2b303a;
}
</style>
