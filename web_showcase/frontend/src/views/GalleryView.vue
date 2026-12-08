<template>
  <div class="gallery-view">
    <div class="view-toolbar">
      <div class="toolbar-left">
        <span class="toolbar-title">缺陷与检测样本取证图库</span>
        <span class="toolbar-sep">|</span>
        <span class="toolbar-meta">当前匹配 {{ filteredRecords.length }} 帧 · 已复核 {{ reviewedCount }} 帧</span>
      </div>
      <div class="filter-group">
        <n-button size="tiny" type="primary" ghost :loading="exportingDataset" @click="handleExportDataset">
          导出真机训练集
        </n-button>
        <button
          v-for="opt in filters"
          :key="opt.value"
          class="filter-btn"
          :class="{ active: filter === opt.value }"
          @click="filter = opt.value"
        >
          {{ opt.label }} ({{ filterCounts[opt.value] }})
        </button>
      </div>
    </div>

    <div v-if="!filteredRecords.length" class="empty-state">
      暂无符合条件的存档帧。请在“检测台”点击“编号存档 (K1)”或在“统计”页载入演示数据。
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
          <span v-if="item.human_label" class="badge-review" :class="reviewBadgeClass(item.human_label)">
            人工:{{ item.human_label }}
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
          <div class="review-actions" @click.stop>
            <button
              class="rev-btn ok"
              :class="{ active: item.human_label === 'OK' }"
              @click="submitReview(item, 'OK')"
            >
              标OK
            </button>
            <button
              class="rev-btn ng"
              :class="{ active: item.human_label === 'NG' }"
              @click="submitReview(item, 'NG')"
            >
              标NG
            </button>
            <button
              class="rev-btn skip"
              :class="{ active: item.human_label === 'EXCLUDE' }"
              @click="submitReview(item, 'EXCLUDE')"
            >
              排除
            </button>
          </div>
        </div>
      </div>
    </div>

    <n-modal v-model:show="previewOpen" preset="card" :title="previewTitle" style="width: 820px">
      <div class="modal-tabs">
        <button type="button" class="mtab-btn" :class="{ active: modalTab === '2d' }" @click="modalTab = '2d'">2D 原图</button>
        <button type="button" class="mtab-btn" :class="{ active: modalTab === 'terrain' }" @click="modalTab = 'terrain'">3D 缺陷地形</button>
        <button type="button" class="mtab-btn" :class="{ active: modalTab === 'relief' }" @click="modalTab = 'relief'">2.5D 立体形貌</button>
      </div>
      <img
        v-if="previewSrc"
        v-show="modalTab === '2d'"
        ref="modalImgRef"
        :src="previewSrc"
        class="modal-img"
        alt="大图预览"
        @load="onModalImgLoad"
      />
      <Surface3DViewer
        v-if="modalTab === 'terrain' || modalTab === 'relief'"
        :mode="modalTab"
        :viz3d="modalViz3d"
        :board-heatmap-url="previewItem?.heatmap_3d_url || ''"
        :status="previewItem?.status || 'OK'"
        :reason="previewItem?.reason || 'PASS'"
      />
    </n-modal>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, ref } from "vue";
import { NButton, NModal, useMessage } from "naive-ui";
import { inspectorApi } from "../api/inspector";
import { extractViz3dFromImageElement } from "../utils/visionEngine";

const Surface3DViewer = defineAsyncComponent(() => import("../components/Surface3DViewer.vue"));

const props = defineProps({
  records: { type: Array, default: () => [] },
});
const emit = defineEmits(["reviewed"]);

const message = useMessage();
const filter = ref("ALL");
const previewOpen = ref(false);
const previewSrc = ref("");
const previewTitle = ref("");
const previewItem = ref(null);
const modalTab = ref("2d");
const modalViz3d = ref(null);
const modalImgRef = ref(null);
const exportingDataset = ref(false);

const reviewedCount = computed(
  () => props.records.filter((r) => r.human_label && r.human_label !== "EXCLUDE").length
);

function reviewBadgeClass(lbl) {
  if (lbl === "OK") return "ok";
  if (lbl === "NG") return "ng";
  return "skip";
}

async function submitReview(item, label) {
  const nextLabel = item.human_label === label ? "" : label;
  const seqId = Number(item.seq_id || item.id || 0);
  if (!seqId) {
    message.warning("该条目缺少 seq_id，暂无法持久化复核标签");
    return;
  }
  try {
    const res = await inspectorApi.reviewRecord(seqId, nextLabel);
    if (res?.ok) {
      message.success(res.message || "复核标签已保存");
      emit("reviewed");
    } else {
      message.warning(res?.message || "保存复核标签失败");
    }
  } catch (err) {
    message.error("保存复核标签失败: " + (err?.message || "网络异常"));
  }
}

async function handleExportDataset() {
  exportingDataset.value = true;
  try {
    const res = await inspectorApi.exportDataset(true);
    if (res?.ok) {
      message.success(res.message || `已导出 OK ${res.good_count ?? 0} / NG ${res.ng_count ?? 0}`);
    } else {
      message.warning(res?.message || "导出真机训练集失败");
    }
  } catch (err) {
    message.error("导出真机训练集失败: " + (err?.message || "网络异常"));
  } finally {
    exportingDataset.value = false;
  }
}

const filters = [
  { label: "全部帧", value: "ALL" },
  { label: "仅 NG 缺陷", value: "NG" },
  { label: "仅 OK 良品", value: "OK" },
  { label: "K230D 板端", value: "k230d" },
];

const filterCounts = computed(() => ({
  ALL: props.records.length,
  NG: props.records.filter((r) => r.status === "NG").length,
  OK: props.records.filter((r) => r.status === "OK").length,
  k230d: props.records.filter((r) => r.source === "k230d").length,
}));

const filteredRecords = computed(() => {
  if (filter.value === "ALL") return props.records;
  if (filter.value === "k230d") return props.records.filter((r) => r.source === "k230d");
  return props.records.filter((r) => r.status === filter.value);
});

function onModalImgLoad() {
  if (modalImgRef.value) {
    modalViz3d.value = extractViz3dFromImageElement(modalImgRef.value);
  }
}

function openPreview(item) {
  if (!item.image_url && !item.image_data) return;
  previewItem.value = item;
  previewSrc.value = item.image_url || item.image_data;
  previewTitle.value = `${item.timestamp || ""} · ${item.status} [${item.reason || "PASS"}]`;
  modalTab.value = "2d";
  modalViz3d.value = null;
  previewOpen.value = true;
}
</script>

<style scoped>
.gallery-view {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #edf2f9;
  overflow-y: auto;
}

.view-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 9px 14px;
  background: #ffffff;
  border-bottom: 1px solid #d5dfee;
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
  color: #0f172a;
}

.toolbar-sep {
  color: #d5dfee;
}

.toolbar-meta {
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #64748b;
}

.filter-group {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.filter-btn {
  height: 28px;
  padding: 0 12px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #ffffff;
  color: #475569;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.filter-btn.active {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
  font-weight: 600;
}

.empty-state {
  padding: 48px 24px;
  text-align: center;
  color: #64748b;
  font-size: 13px;
}

.gallery-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 10px;
  padding: 14px;
}

.frame-card {
  background: #ffffff;
  border: 1px solid #d5dfee;
  border-radius: 2px;
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.15s;
}

.frame-card:hover {
  border-color: #1d4ed8;
}

.frame-thumb {
  position: relative;
  height: 150px;
  background: #0f172a;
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
  font-family: var(--font-num);
  font-size: 12px;
  color: #94a3b8;
}

.badge-status {
  position: absolute;
  top: 6px;
  left: 6px;
  padding: 2px 6px;
  font-family: var(--font-num);
  font-size: 11.5px;
  font-weight: 700;
  border-radius: 2px;
  color: #ffffff;
}

.badge-status.ok {
  background: #16a34a;
}

.badge-status.ng {
  background: #dc2626;
}

.badge-source {
  position: absolute;
  top: 6px;
  right: 6px;
  padding: 2px 6px;
  font-family: var(--font-num);
  font-size: 11px;
  font-weight: 600;
  background: rgba(255, 255, 255, 0.92);
  border: 1px solid #cbd7ea;
  color: #1e40af;
  border-radius: 2px;
}

.frame-meta {
  padding: 8px 10px;
  border-top: 1px solid #d5dfee;
}

.meta-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}

.meta-reason {
  font-family: var(--font-num);
  font-size: 12px;
  font-weight: 600;
  color: #0f172a;
}

.meta-time {
  font-family: var(--font-num);
  font-size: 11px;
  color: #64748b;
}

.meta-nums {
  display: flex;
  justify-content: space-between;
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #475569;
}

.modal-img {
  width: 100%;
  border-radius: 2px;
  border: 1px solid #d5dfee;
  display: block;
}

.badge-review {
  position: absolute;
  bottom: 6px;
  left: 6px;
  padding: 2px 6px;
  font-family: var(--font-num);
  font-size: 10.5px;
  font-weight: 700;
  color: #ffffff;
  border-radius: 2px;
}

.badge-review.ok {
  background: #0284c7;
}

.badge-review.ng {
  background: #b91c1c;
}

.badge-review.skip {
  background: #64748b;
}

.review-actions {
  display: flex;
  gap: 5px;
  margin-top: 7px;
  padding-top: 6px;
  border-top: 1px dashed #e2e8f0;
}

.rev-btn {
  flex: 1;
  height: 22px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #f8fafc;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.rev-btn.ok.active {
  background: #0284c7;
  border-color: #0284c7;
  color: #ffffff;
}

.rev-btn.ng.active {
  background: #dc2626;
  border-color: #dc2626;
  color: #ffffff;
}

.rev-btn.skip.active {
  background: #475569;
  border-color: #475569;
  color: #ffffff;
}

.modal-tabs {
  display: flex;
  gap: 6px;
  margin-bottom: 10px;
}

.mtab-btn {
  height: 26px;
  padding: 0 11px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #f4f7fc;
  color: #334155;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.mtab-btn.active {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
}

.modal-img {
  width: 100%;
  border-radius: 2px;
  border: 1px solid #d5dfee;
  display: block;
}
</style>
