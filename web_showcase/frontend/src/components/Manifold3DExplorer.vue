<template>
  <div class="m3d-shell">
    <div class="m3d-topbar">
      <div class="m3d-left">
        <span class="m3d-badge">3D 高维特征空间与决策超球</span>
        <div class="m3d-mode-tabs">
          <button
            type="button"
            class="mode-btn"
            :class="{ active: activeView === 'uni16' }"
            @click="switchView('uni16')"
          >
            Uni16 16域特征流形
          </button>
          <button
            type="button"
            class="mode-btn"
            :class="{ active: activeView === 'patchcore' }"
            @click="switchView('patchcore')"
          >
            PatchCore 原型超球演化
          </button>
        </div>
      </div>
      <div v-if="activeView === 'uni16' && uniMeta" class="m3d-stats">
        <span>样本 <b>{{ uniMeta.num_points }}</b></span>
        <span>域准确率 <b class="ok">{{ uniMeta.domain_acc_pct }}%</b></span>
        <span>PCA 方差 <b>{{ evrText }}</b></span>
      </div>
      <div v-else-if="activeView === 'patchcore' && activeSphereStats" class="m3d-stats">
        <span>原型数 <b>{{ activeSphereStats.bank_protos }}</b></span>
        <span>OK 均值 r <b>{{ activeSphereStats.normal_mean_r }}</b></span>
        <span>NG 均值 r <b class="ng">{{ activeSphereStats.defect_mean_r }}</b></span>
        <span>分离裕度 <b :class="activeSphereStats.margin >= 0 ? 'ok' : 'ng'">{{ activeSphereStats.margin >= 0 ? '+' : '' }}{{ activeSphereStats.margin }}</b></span>
      </div>
    </div>

    <div v-if="activeView === 'uni16' && uniDomains.length" class="m3d-subbar">
      <button
        type="button"
        class="dom-chip"
        :class="{ active: selectedDomain === 'ALL' }"
        @click="selectDomain('ALL')"
      >
        全部 16 域
      </button>
      <button
        v-for="(dom, idx) in uniDomains"
        :key="dom"
        type="button"
        class="dom-chip"
        :class="{ active: selectedDomain === dom }"
        @click="selectDomain(dom)"
      >
        <i class="dom-dot" :style="{ background: domainHex(idx) }" />{{ dom }}
      </button>
    </div>

    <div v-else-if="activeView === 'patchcore'" class="m3d-subbar">
      <button
        v-for="c in sphereCases"
        :key="c.key"
        type="button"
        class="dom-chip"
        :class="{ active: activeSphereKey === c.key }"
        @click="selectSphereCase(c.key)"
      >
        {{ c.label }}
      </button>
    </div>

    <div ref="stageEl" class="m3d-viewport">
      <canvas v-if="webglFailed" ref="fallbackCanvasEl" class="m3d-fallback" />
      <div class="m3d-hud-tl">
        {{ activeView === "uni16" ? "悬停点云查看域标签与异常分 · 拖拽旋转" : "深蓝=Bank核心 · 半透明球面=r判定边界 · 红点=NG异常突围" }}
      </div>
      <div class="m3d-hud-tr">
        <button type="button" class="hud-btn" :class="{ active: autoSpin }" @click="toggleSpin">
          {{ autoSpin ? "停止旋转" : "自动旋转" }}
        </button>
        <button type="button" class="hud-btn" @click="resetCam">重置视角</button>
      </div>
      <div v-if="hoverInfo" class="hover-tooltip" :style="{ left: hoverPos.x + 'px', top: hoverPos.y + 'px' }">
        <div class="ht-title">{{ hoverInfo.title }}</div>
        <div class="ht-line">{{ hoverInfo.sub }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import * as THREE from "three";
import { attachOrbitDrag, createMetrologyStage, disposeThreeStage } from "../utils/threeHelper";

const sphereCases = [
  { key: "v4_metal_nut", label: "v4 metal_nut (+1.607)" },
  { key: "v4_bottle", label: "v4 bottle (+1.463)" },
  { key: "v4_kolektor_sdd2", label: "v4 kolektor_sdd2 (+0.200)" },
  { key: "v4_screw", label: "v4 screw (+0.003)" },
  { key: "v4_screw_aligned", label: "v4 screw_aligned (+0.005)" },
  { key: "v3_screw", label: "v3 baseline (-0.021 退化)" },
];

const palette = [
  "#1d4ed8", "#0284c7", "#0d9488", "#059669",
  "#65a30d", "#d97706", "#ea580c", "#dc2626",
  "#be123c", "#9333ea", "#6d28d9", "#4f46e5",
  "#2563eb", "#0891b2", "#b45309", "#334155",
];

function domainHex(idx) {
  return palette[idx % palette.length];
}

const stageEl = ref(null);
const fallbackCanvasEl = ref(null);
const activeView = ref("uni16");
const selectedDomain = ref("ALL");
const activeSphereKey = ref("v4_metal_nut");
const autoSpin = ref(true);
const webglFailed = ref(false);
const embData = ref(null);
const hoverInfo = ref(null);
const hoverPos = ref({ x: 16, y: 16 });

let renderer = null;
let scene = null;
let camera = null;
let orbit = null;
let contentGroup = null;
let resizeObs = null;
let rafId = 0;

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
let interactiveMesh = null;
let interactiveMeta = [];

const uniMeta = computed(() => embData.value?.uni16 || null);
const uniDomains = computed(() => uniMeta.value?.domains || []);
const evrText = computed(() => {
  const evr = uniMeta.value?.explained_variance || [];
  return evr.map((v) => `${(v * 100).toFixed(1)}%`).join(" / ");
});
const activeSphere = computed(() => embData.value?.patchcore_spheres?.[activeSphereKey.value] || null);
const activeSphereStats = computed(() => activeSphere.value?.stats || null);

function switchView(v) {
  activeView.value = v;
  hoverInfo.value = null;
  rebuildScene();
}

function selectDomain(dom) {
  selectedDomain.value = dom;
  hoverInfo.value = null;
  rebuildScene();
}

function selectSphereCase(key) {
  activeSphereKey.value = key;
  hoverInfo.value = null;
  rebuildScene();
}

function toggleSpin() {
  autoSpin.value = !autoSpin.value;
  if (orbit) orbit.setAutoSpin(autoSpin.value);
}

function resetCam() {
  if (orbit) orbit.reset([3.1, 2.35, 3.6], [0, 0, 0]);
}

function clearContent() {
  interactiveMesh = null;
  interactiveMeta = [];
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

function buildUni16Points() {
  const u = uniMeta.value;
  if (!u || !Array.isArray(u.points)) return;

  // Axis frame cube
  const boxGeo = new THREE.BoxGeometry(3.6, 3.6, 3.6);
  contentGroup.add(
    new THREE.LineSegments(
      new THREE.EdgesGeometry(boxGeo),
      new THREE.LineBasicMaterial({ color: 0xcbd5e1, transparent: true, opacity: 0.7 })
    )
  );

  // Normalize x, y, z into [-1.6, 1.6]
  let maxAbs = 1e-4;
  for (const p of u.points) {
    maxAbs = Math.max(maxAbs, Math.abs(p.x), Math.abs(p.y), Math.abs(p.z));
  }
  const s = 1.55 / maxAbs;

  const sphereGeo = new THREE.SphereGeometry(0.048, 12, 12);
  const instMat = new THREE.MeshStandardMaterial({ roughness: 0.35, metalness: 0.15 });
  const inst = new THREE.InstancedMesh(sphereGeo, instMat, u.points.length);
  const dummy = new THREE.Object3D();
  const col = new THREE.Color();

  u.points.forEach((p, idx) => {
    const isMatch = selectedDomain.value === "ALL" || p.domain === selectedDomain.value;
    const sc = isMatch ? (selectedDomain.value === "ALL" ? 1.0 : 1.45) : 0.42;
    dummy.position.set(p.x * s, p.y * s, p.z * s);
    dummy.scale.setScalar(sc);
    dummy.updateMatrix();
    inst.setMatrixAt(idx, dummy.matrix);

    if (isMatch) {
      col.set(domainHex(p.dom_id ?? 0));
    } else {
      col.set("#cbd5e1");
    }
    inst.setColorAt(idx, col);
    interactiveMeta.push({
      title: `${p.domain} (${p.label} → ${p.pred})`,
      sub: `置信 ${(Number(p.conf || 0) * 100).toFixed(1)}% · 异常分 ${Number(p.anomaly_score || 0).toFixed(3)} · ${p.file || ""}`,
    });
  });
  inst.instanceMatrix.needsUpdate = true;
  if (inst.instanceColor) inst.instanceColor.needsUpdate = true;
  contentGroup.add(inst);
  interactiveMesh = inst;
}

function buildPatchCoreSphere() {
  const sp = activeSphere.value;
  if (!sp || !Array.isArray(sp.points)) return;

  // Map radial distance relative to threshold_r onto normalized sphere radius ~1.05
  const thr = Math.max(0.015, Number(sp.threshold_r || 0.2));
  const visRadius = 1.05;

  // Decision boundary translucent sphere
  const bGeo = new THREE.SphereGeometry(visRadius, 28, 20);
  const bMat = new THREE.MeshBasicMaterial({
    color: 0x0284c7,
    transparent: true,
    opacity: 0.12,
    depthWrite: false,
  });
  contentGroup.add(new THREE.Mesh(bGeo, bMat));
  contentGroup.add(
    new THREE.LineSegments(
      new THREE.WireframeGeometry(new THREE.SphereGeometry(visRadius, 18, 12)),
      new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.32 })
    )
  );

  // Origin core marker
  contentGroup.add(
    new THREE.Mesh(
      new THREE.SphereGeometry(0.11, 16, 16),
      new THREE.MeshStandardMaterial({ color: 0x1e3a8a, roughness: 0.3, metalness: 0.4 })
    )
  );

  const ptGeo = new THREE.SphereGeometry(0.045, 10, 10);
  const inst = new THREE.InstancedMesh(
    ptGeo,
    new THREE.MeshStandardMaterial({ roughness: 0.32, metalness: 0.12 }),
    sp.points.length
  );
  const dummy = new THREE.Object3D();
  const col = new THREE.Color();

  sp.points.forEach((p, idx) => {
    const dir = new THREE.Vector3(p.x, p.y, p.z);
    if (dir.lengthSq() < 1e-6) dir.set(1, 0, 0);
    dir.normalize();

    let normR = 0.2;
    if (p.kind === "bank") {
      normR = 0.25 + ((idx % 7) / 14);
      col.set("#1e3a8a");
    } else {
      const ratio = Number(p.r || 0) / thr;
      normR = p.kind === "normal" ? Math.min(0.96, 0.35 + ratio * 0.55) : Math.max(1.12, Math.min(2.35, ratio * visRadius));
      col.set(p.kind === "normal" ? "#059669" : "#dc2626");
    }
    const pos = dir.multiplyScalar(normR);
    dummy.position.copy(pos);
    dummy.scale.setScalar(p.kind === "defect" ? 1.35 : p.kind === "bank" ? 0.78 : 1.0);
    dummy.updateMatrix();
    inst.setMatrixAt(idx, dummy.matrix);
    inst.setColorAt(idx, col);

    interactiveMeta.push({
      title: `PatchCore (${p.kind.toUpperCase()})`,
      sub: `Cosine 距离 r = ${Number(p.r || 0).toFixed(4)} · 阈值 r = ${thr.toFixed(4)}`,
    });
  });

  inst.instanceMatrix.needsUpdate = true;
  if (inst.instanceColor) inst.instanceColor.needsUpdate = true;
  contentGroup.add(inst);
  interactiveMesh = inst;
}

function drawCanvas2DFallback() {
  const cv = fallbackCanvasEl.value;
  if (!cv || !stageEl.value) return;
  cv.width = stageEl.value.clientWidth || 640;
  cv.height = stageEl.value.clientHeight || 360;
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  ctx.fillStyle = "#f1f5f9";
  ctx.fillRect(0, 0, cv.width, cv.height);
  const cx = cv.width / 2;
  const cy = cv.height / 2;
  if (activeView.value === "uni16" && uniMeta.value?.points) {
    uniMeta.value.points.forEach((p) => {
      ctx.fillStyle = domainHex(p.dom_id || 0);
      ctx.beginPath();
      ctx.arc(cx + p.x * 11, cy - p.y * 11, 3.2, 0, Math.PI * 2);
      ctx.fill();
    });
  } else if (activeSphere.value?.points) {
    ctx.strokeStyle = "#0284c7";
    ctx.beginPath();
    ctx.arc(cx, cy, 85, 0, Math.PI * 2);
    ctx.stroke();
  }
}

function rebuildScene() {
  if (webglFailed.value) {
    nextTick(drawCanvas2DFallback);
    return;
  }
  if (!contentGroup) return;
  clearContent();
  if (activeView.value === "uni16") buildUni16Points();
  else buildPatchCoreSphere();
}

function onPointerMove(e) {
  if (!renderer || !camera || !interactiveMesh) {
    hoverInfo.value = null;
    return;
  }
  const rect = renderer.domElement.getBoundingClientRect();
  pointerNdc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointerNdc, camera);
  const hits = raycaster.intersectObject(interactiveMesh, false);
  if (hits.length > 0 && hits[0].instanceId != null) {
    hoverInfo.value = interactiveMeta[hits[0].instanceId] || null;
    hoverPos.value = {
      x: Math.min(rect.width - 230, Math.max(10, e.clientX - rect.left + 12)),
      y: Math.min(rect.height - 60, Math.max(10, e.clientY - rect.top - 10)),
    };
  } else {
    hoverInfo.value = null;
  }
}

onMounted(async () => {
  try {
    const resp = await fetch("/embeddings_3d.json");
    if (resp.ok) embData.value = await resp.json();
  } catch {
    /* ignore */
  }
  await nextTick();
  const el = stageEl.value;
  if (!el) return;

  try {
    const res = createMetrologyStage(el, {
      bgHex: 0xf8fafc,
      fov: 42,
      camPos: [3.1, 2.35, 3.6],
    });
    renderer = res.renderer;
    scene = res.scene;
    camera = res.camera;

    const grid = new THREE.GridHelper(5.0, 16, 0xcbd5e1, 0xe2e8f0);
    grid.position.y = -1.85;
    scene.add(grid);

    contentGroup = new THREE.Group();
    scene.add(contentGroup);

    orbit = attachOrbitDrag(renderer.domElement, camera, new THREE.Vector3(0, 0, 0), {
      minDist: 2.0,
      maxDist: 10.0,
      autoSpin: autoSpin.value,
    });
    renderer.domElement.addEventListener("pointermove", onPointerMove);

    resizeObs = new ResizeObserver(() => {
      if (!renderer || !camera || !el) return;
      const w = Math.max(320, el.clientWidth);
      const h = Math.max(240, el.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObs.observe(el);

    rebuildScene();
    const tick = () => {
      rafId = requestAnimationFrame(tick);
      if (orbit) orbit.update(0.014);
      if (renderer && scene && camera) renderer.render(scene, camera);
    };
    tick();
  } catch {
    webglFailed.value = true;
    rebuildScene();
  }
});

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId);
  if (resizeObs) resizeObs.disconnect();
  if (renderer?.domElement) renderer.domElement.removeEventListener("pointermove", onPointerMove);
  if (orbit) orbit.detach();
  disposeThreeStage(renderer, scene, stageEl.value);
  renderer = null;
  scene = null;
  camera = null;
});
</script>

<style scoped>
.m3d-shell {
  background: #ffffff;
  border-top: 1px solid #d5dfee;
  display: flex;
  flex-direction: column;
}

.m3d-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 7px 14px;
  background: #f4f7fc;
  border-bottom: 1px solid #d5dfee;
}

.m3d-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.m3d-badge {
  background: #1d4ed8;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
}

.m3d-mode-tabs {
  display: flex;
  gap: 4px;
}

.mode-btn {
  height: 24px;
  padding: 0 9px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #ffffff;
  color: #334155;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
}
.mode-btn.active {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
}

.m3d-stats {
  display: flex;
  gap: 10px;
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #475569;
}
.m3d-stats b.ok { color: #059669; }
.m3d-stats b.ng { color: #dc2626; }

.m3d-subbar {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 6px 14px;
  background: #ffffff;
  border-bottom: 1px solid #eef2f8;
}

.dom-chip {
  height: 22px;
  padding: 0 7px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #f8fafc;
  color: #334155;
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
}
.dom-chip.active {
  background: #1e40af;
  border-color: #1e40af;
  color: #ffffff;
}
.dom-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  display: inline-block;
}

.m3d-viewport {
  position: relative;
  height: 360px;
  background: #f8fafc;
}

.m3d-fallback {
  width: 100%;
  height: 100%;
  display: block;
}

.m3d-hud-tl {
  position: absolute;
  top: 8px;
  left: 10px;
  pointer-events: none;
  font-size: 11px;
  color: #475569;
  background: rgba(255, 255, 255, 0.88);
  padding: 2px 8px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
}

.m3d-hud-tr {
  position: absolute;
  top: 8px;
  right: 10px;
  display: flex;
  gap: 5px;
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
.hud-btn.active {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
}

.hover-tooltip {
  position: absolute;
  pointer-events: none;
  background: rgba(15, 23, 42, 0.92);
  color: #ffffff;
  padding: 5px 8px;
  border-radius: 2px;
  font-size: 11px;
  max-width: 240px;
}
.ht-title { font-weight: 700; color: #93c5fd; }
.ht-line { font-family: var(--font-num); font-size: 10.5px; color: #e2e8f0; }
</style>
