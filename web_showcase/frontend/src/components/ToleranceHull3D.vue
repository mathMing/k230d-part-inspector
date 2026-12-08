<template>
  <div class="hull-shell">
    <div class="hull-topbar">
      <div class="hull-left">
        <span class="hull-badge">3D 联合公差包络体 (Area × Circularity × AI Score)</span>
        <span class="hull-meta">
          X: 面积偏差 ±{{ areaLimitPct }}% · Y: 圆度偏差 ±{{ circLimitPct }} · Z: AI 异常分阈值 {{ anomalyThresh.toFixed(2) }}
        </span>
      </div>
      <div class="hull-legend">
        <span class="leg"><i class="dot ok" />箱内 OK ({{ counts.ok }})</span>
        <span class="leg"><i class="dot geo" />越界几何 NG ({{ counts.geoNg }})</span>
        <span class="leg"><i class="dot ai" />破顶纹理 NG ({{ counts.aiNg }})</span>
      </div>
    </div>

    <div ref="stageEl" class="hull-viewport">
      <canvas v-if="webglFailed" ref="fallbackCanvasEl" class="hull-fallback" />
      <div class="hull-hint">点击任意样本球体可立即弹出该帧档案预览 · 拖拽旋转 · 滚轮缩放</div>
      <div class="hull-actions">
        <button type="button" class="hud-btn" @click="resetCam">重置视角</button>
      </div>
      <div v-if="hoverItem" class="hover-tip" :style="{ left: hoverPos.x + 'px', top: hoverPos.y + 'px' }">
        <div class="ht-id">{{ hoverItem.part_code || "#" + hoverItem.seq_id }} · {{ hoverItem.status }} ({{ hoverItem.reason }})</div>
        <div class="ht-num">
          ΔArea {{ hoverItem.dArea.toFixed(1) }}% · ΔCirc {{ hoverItem.dCirc.toFixed(1) }} · AI {{ Number(hoverItem.anomaly_score || 0).toFixed(2) }}
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import { attachOrbitDrag, createMetrologyStage, disposeThreeStage } from "../utils/threeHelper";

const props = defineProps({
  records: { type: Array, default: () => [] },
  areaRatio: { type: Number, default: 0.12 },
  circDiff: { type: Number, default: 0.18 },
  anomalyThresh: { type: Number, default: 0.45 },
});

const emit = defineEmits(["select-record"]);

const stageEl = ref(null);
const fallbackCanvasEl = ref(null);
const webglFailed = ref(false);
const hoverItem = ref(null);
const hoverPos = ref({ x: 14, y: 14 });

let renderer = null;
let scene = null;
let camera = null;
let orbit = null;
let contentGroup = null;
let resizeObs = null;
let rafId = 0;

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
let pointMesh = null;
let mappedRecords = [];

const areaLimitPct = computed(() => Math.round((Number(props.areaRatio) || 0.12) * 100));
const circLimitPct = computed(() => Math.round((Number(props.circDiff) || 0.18) * 100));

const pointsData = computed(() => {
  const recs = props.records || [];
  const okRecs = recs.filter((r) => r.status === "OK" && r.area > 0);
  const baseArea = okRecs.length
    ? okRecs.reduce((s, r) => s + Number(r.area || 0), 0) / okRecs.length
    : 31800;
  const baseCirc = okRecs.length
    ? okRecs.reduce((s, r) => s + Number(r.circularity || 0), 0) / okRecs.length
    : 0.726;

  return recs.map((r) => {
    const dArea = ((Number(r.area || baseArea) - baseArea) / Math.max(1, baseArea)) * 100;
    const dCirc = (Number(r.circularity || baseCirc) - baseCirc) * 100;
    const ai = Number(r.anomaly_score || 0);
    const kind =
      r.status === "OK"
        ? "ok"
        : ai >= props.anomalyThresh
        ? "ai"
        : "geo";
    return { ...r, dArea, dCirc, ai, kind };
  });
});

const counts = computed(() => {
  let ok = 0;
  let geoNg = 0;
  let aiNg = 0;
  for (const p of pointsData.value) {
    if (p.kind === "ok") ok++;
    else if (p.kind === "ai") aiNg++;
    else geoNg++;
  }
  return { ok, geoNg, aiNg };
});

function resetCam() {
  if (orbit) orbit.reset([3.1, 2.3, 3.5], [0, 0.55, 0]);
}

function clearGroup() {
  pointMesh = null;
  mappedRecords = [];
  if (!contentGroup) return;
  for (const obj of [...contentGroup.children]) {
    contentGroup.remove(obj);
    if (obj.geometry) obj.geometry.dispose();
    if (obj.material) {
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const m of mats) m.dispose();
    }
  }
}

function rebuildHull() {
  const pts = pointsData.value;
  if (webglFailed.value) {
    nextTick(() => draw2DFallback(pts));
    return;
  }
  if (!contentGroup) return;
  clearGroup();

  // Map tolerance cuboid bounds into normalized stage coordinates
  const scaleX = 1.15 / Math.max(5, areaLimitPct.value);
  const scaleZ = 1.15 / Math.max(5, circLimitPct.value);
  const scaleY = 2.2;

  const boxW = areaLimitPct.value * 2 * scaleX;
  const boxD = circLimitPct.value * 2 * scaleZ;
  const boxH = props.anomalyThresh * scaleY;

  const hullGeo = new THREE.BoxGeometry(boxW, boxH, boxD);
  const hullMesh = new THREE.Mesh(
    hullGeo,
    new THREE.MeshBasicMaterial({
      color: 0x059669,
      transparent: true,
      opacity: 0.12,
      depthWrite: false,
    })
  );
  hullMesh.position.set(0, boxH * 0.5, 0);
  contentGroup.add(hullMesh);

  const hullWire = new THREE.LineSegments(
    new THREE.EdgesGeometry(hullGeo),
    new THREE.LineBasicMaterial({ color: 0x059669, transparent: true, opacity: 0.72 })
  );
  hullWire.position.copy(hullMesh.position);
  contentGroup.add(hullWire);

  // Sample spheres
  if (pts.length > 0) {
    const sGeo = new THREE.SphereGeometry(0.085, 16, 16);
    const inst = new THREE.InstancedMesh(
      sGeo,
      new THREE.MeshStandardMaterial({ roughness: 0.28, metalness: 0.18 }),
      pts.length
    );
    const dummy = new THREE.Object3D();
    const col = new THREE.Color();

    pts.forEach((p, idx) => {
      const x = Math.max(-2.4, Math.min(2.4, p.dArea * scaleX));
      const z = Math.max(-2.4, Math.min(2.4, p.dCirc * scaleZ));
      const y = Math.max(0.05, Math.min(2.4, p.ai * scaleY));
      dummy.position.set(x, y, z);
      dummy.scale.setScalar(p.kind === "ok" ? 0.9 : 1.25);
      dummy.updateMatrix();
      inst.setMatrixAt(idx, dummy.matrix);
      col.set(p.kind === "ok" ? "#059669" : p.kind === "ai" ? "#dc2626" : "#d97706");
      inst.setColorAt(idx, col);
      mappedRecords.push(p);
    });
    inst.instanceMatrix.needsUpdate = true;
    if (inst.instanceColor) inst.instanceColor.needsUpdate = true;
    contentGroup.add(inst);
    pointMesh = inst;
  }
}

function draw2DFallback(pts) {
  const cv = fallbackCanvasEl.value;
  if (!cv || !stageEl.value) return;
  cv.width = stageEl.value.clientWidth || 640;
  cv.height = stageEl.value.clientHeight || 260;
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  ctx.fillStyle = "#f8fafc";
  ctx.fillRect(0, 0, cv.width, cv.height);
  const cx = cv.width / 2;
  const cy = cv.height / 2 + 20;
  ctx.strokeStyle = "#059669";
  ctx.strokeRect(cx - 75, cy - 60, 150, 90);
  pts.forEach((p) => {
    ctx.fillStyle = p.kind === "ok" ? "#059669" : p.kind === "ai" ? "#dc2626" : "#d97706";
    ctx.beginPath();
    ctx.arc(cx + p.dArea * 4, cy - p.ai * 90, 5, 0, Math.PI * 2);
    ctx.fill();
  });
}

function pickHit(e) {
  if (!renderer || !camera || !pointMesh) return null;
  const rect = renderer.domElement.getBoundingClientRect();
  pointerNdc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointerNdc, camera);
  const hits = raycaster.intersectObject(pointMesh, false);
  if (hits.length > 0 && hits[0].instanceId != null) {
    return { rec: mappedRecords[hits[0].instanceId], rect };
  }
  return null;
}

function onMove(e) {
  const hit = pickHit(e);
  if (hit?.rec) {
    hoverItem.value = hit.rec;
    hoverPos.value = {
      x: Math.min(hit.rect.width - 230, Math.max(10, e.clientX - hit.rect.left + 12)),
      y: Math.min(hit.rect.height - 55, Math.max(10, e.clientY - hit.rect.top - 10)),
    };
  } else {
    hoverItem.value = null;
  }
}

function onClick(e) {
  const hit = pickHit(e);
  if (hit?.rec) emit("select-record", hit.rec);
}

watch(
  [() => props.records, () => props.areaRatio, () => props.circDiff, () => props.anomalyThresh],
  rebuildHull,
  { deep: true }
);

onMounted(async () => {
  await nextTick();
  const el = stageEl.value;
  if (!el) return;
  try {
    const res = createMetrologyStage(el, {
      bgHex: 0xf8fafc,
      fov: 42,
      camPos: [3.1, 2.3, 3.5],
    });
    renderer = res.renderer;
    scene = res.scene;
    camera = res.camera;

    const grid = new THREE.GridHelper(5.4, 18, 0x94a3b8, 0xe2e8f0);
    scene.add(grid);

    contentGroup = new THREE.Group();
    scene.add(contentGroup);

    orbit = attachOrbitDrag(renderer.domElement, camera, new THREE.Vector3(0, 0.55, 0), {
      minDist: 2.0,
      maxDist: 10.0,
    });
    renderer.domElement.addEventListener("pointermove", onMove);
    renderer.domElement.addEventListener("click", onClick);

    resizeObs = new ResizeObserver(() => {
      if (!renderer || !camera || !el) return;
      const w = Math.max(320, el.clientWidth);
      const h = Math.max(220, el.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObs.observe(el);

    rebuildHull();
    const tick = () => {
      rafId = requestAnimationFrame(tick);
      if (orbit) orbit.update(0.016);
      if (renderer && scene && camera) renderer.render(scene, camera);
    };
    tick();
  } catch {
    webglFailed.value = true;
    rebuildHull();
  }
});

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId);
  if (resizeObs) resizeObs.disconnect();
  if (renderer?.domElement) {
    renderer.domElement.removeEventListener("pointermove", onMove);
    renderer.domElement.removeEventListener("click", onClick);
  }
  if (orbit) orbit.detach();
  disposeThreeStage(renderer, scene, stageEl.value);
  renderer = null;
  scene = null;
  camera = null;
});
</script>

<style scoped>
.hull-shell {
  background: #ffffff;
  border-bottom: 1px solid #d5dfee;
}

.hull-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 7px 14px;
  background: #f4f7fc;
  border-bottom: 1px solid #d5dfee;
}

.hull-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.hull-badge {
  background: #1d4ed8;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
}

.hull-meta {
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #475569;
}

.hull-legend {
  display: flex;
  gap: 10px;
  font-size: 11.5px;
  color: #334155;
}
.leg { display: inline-flex; align-items: center; gap: 4px; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.dot.ok { background: #059669; }
.dot.geo { background: #d97706; }
.dot.ai { background: #dc2626; }

.hull-viewport {
  position: relative;
  height: 290px;
  background: #f8fafc;
}

.hull-fallback {
  width: 100%;
  height: 100%;
  display: block;
}

.hull-hint {
  position: absolute;
  bottom: 8px;
  left: 10px;
  pointer-events: none;
  font-size: 11px;
  color: #475569;
  background: rgba(255, 255, 255, 0.9);
  padding: 2px 8px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
}

.hull-actions {
  position: absolute;
  top: 8px;
  right: 10px;
}

.hud-btn {
  height: 24px;
  padding: 0 8px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.92);
  color: #1e293b;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.hover-tip {
  position: absolute;
  pointer-events: none;
  background: rgba(15, 23, 42, 0.92);
  color: #ffffff;
  padding: 5px 8px;
  border-radius: 2px;
  font-size: 11px;
}
.ht-id { font-weight: 700; color: #93c5fd; }
.ht-num { font-family: var(--font-num); font-size: 10.5px; color: #e2e8f0; }
</style>
