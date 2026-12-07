<template>
  <div>
    <n-card size="small" style="margin-bottom:12px">
      <div class="toolbar">
        <span style="font-weight:600">异常件与留证图像档案馆</span>
        <n-space size="small">
          <n-button
            v-for="f in filters"
            :key="f.key"
            size="small"
            :type="filter === f.key ? 'primary' : 'default'"
            @click="filter = f.key"
          >
            {{ f.label }}
          </n-button>
        </n-space>
      </div>
    </n-card>

    <n-empty v-if="!filtered.length" description="当前筛选条件下暂无图像留证记录" style="margin-top:40px" />

    <div v-else class="gallery-grid">
      <div v-for="r in filtered" :key="r.part_code" class="gallery-item" @click="open(r)">
        <img :src="`/qc_images/${r.image_file}`" :alt="r.part_code" />
        <div class="gallery-meta">
          <div class="meta-top">
            <strong class="mono">{{ r.part_code }}</strong>
            <n-tag size="tiny" :type="r.status === 'OK' ? 'success' : 'error'">{{ r.status }} · {{ r.reason }}</n-tag>
          </div>
          <div class="muted mono">面积:{{ r.area }} · 棱边:{{ r.seg_cnt }} · {{ r.cycle_ms }}ms</div>
        </div>
      </div>
    </div>

    <n-modal v-model:show="modalVisible" preset="card" :title="modalTitle" style="width: 680px">
      <img :src="modalUrl" style="width:100%;max-height:460px;object-fit:contain;background:#0d0f12;border-radius:4px" />
      <div class="muted mono" style="margin-top:8px">{{ modalMeta }}</div>
    </n-modal>
  </div>
</template>

<script setup>
import { ref, computed } from "vue";

const props = defineProps({ records: { type: Array, required: true } });

const filter = ref("ALL");
const filters = [
  { key: "ALL", label: "全部档案" },
  { key: "NG", label: "仅不合格 (NG)" },
  { key: "OK", label: "仅合格 (OK)" },
  { key: "k230d", label: "仅 K230D 真机" }
];

const modalVisible = ref(false);
const modalUrl = ref("");
const modalTitle = ref("");
const modalMeta = ref("");

const filtered = computed(() =>
  [...props.records].reverse().filter((r) => {
    if (!r.image_file) return false;
    if (filter.value === "NG") return r.status === "NG";
    if (filter.value === "OK") return r.status === "OK";
    if (filter.value === "k230d") return r.source === "k230d";
    return true;
  })
);

function open(r) {
  modalUrl.value = `/qc_images/${r.image_file}`;
  modalTitle.value = `${r.part_code} (${r.status} · ${r.reason})`;
  modalMeta.value = `时间:${r.timestamp} | 面积:${r.area} | 周长:${r.perim} | 圆度:${r.circularity} | 棱边:${r.seg_cnt}`;
  modalVisible.value = true;
}
</script>

<style scoped>
.toolbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
.gallery-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; }
.gallery-item { background: #1c1f26; border: 1px solid #303542; border-radius: 4px; overflow: hidden; cursor: pointer; }
.gallery-item:hover { border-color: #2b7de9; }
.gallery-item img { width: 100%; height: 175px; object-fit: cover; background: #0d0f12; display: block; }
.gallery-meta { padding: 8px 10px; }
.meta-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 3px; }
.muted { font-size: 12px; color: #8b93a6; }
</style>
