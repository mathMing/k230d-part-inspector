<template>
  <div class="s3d-shell">
    <div class="s3d-topbar">
      <div class="s3d-left">
        <span class="s3d-badge">{{ mode === "relief" ? "2.5D 立体形貌" : "3D 能量地形" }}</span>
        <span class="s3d-source-meta">{{ activeSourceLabel }}</span>
        <span v-if="activeStats.maxScore != null" class="s3d-metric">
          峰值能量 <b>{{ activeStats.maxScore.toFixed(3) }}</b>
        </span>
        <span v-if="activeStats.predText" class="s3d-metric">
          AI 判别 <b :class="activeStats.isNg ? 'ng' : 'ok'">{{ activeStats.predText }}</b>
        </span>
      </div>
      <div class="s3d-presets">
        <button
          v-if="hasPrimaryInput"
          type="button"
          class="preset-chip"
          :class="{ active: presetKey === 'live' }"
          @click="selectSource('live')"
        >
          当前输入
        </button>
        <button
          v-for="p in simPresets"
          :key="p.key"
          type="button"
          class="preset-chip"
          :class="{ active: presetKey === p.key }"
          @click="selectSource(p.key)"
        >
          INT8: {{ p.label }}
        </button>
      </div>
    </div>

    <div ref="stageEl" class="s3d-viewport">
      <canvas v-if="webglFailed" ref="fallbackCanvasEl" class="s3d-fallback-canvas" />
      <div class="s3d-hud-tl">
        <span>拖拽旋转 · 滚轮缩放</span>
        <span v-if="webglFailed" class="fallback-pill">Canvas 2D 等轴测回退模式</span>
      </div>
      <div class="s3d-hud-tr">
        <button type="button" class="hud-btn" :class="{ active: autoSpin }" @click="toggleSpin">
          {{ autoSpin ? "停止旋转" : "自动旋转" }}
        </button>
        <button type="button" class="hud-btn" @click="resetCam">重置视角</button>
      </div>
    </div>

    <div class="s3d-bottom-bar">
      <div class="ctrl-grp">
        <label class="ctrl-lbl">告警阈值 {{ thresh.toFixed(2) }}</label>
        <input v-model.number="thresh" type="range" min="0.15" max="0.85" step="0.02" class="s3d-slider" />
      </div>
      <div class="ctrl-grp">
        <label class="ctrl-lbl">垂直增益 {{ zScale.toFixed(2) }}x</label>
        <input v-model.number="zScale" type="range" min="0.5" max="2.4" step="0.1" class="s3d-slider" />
      </div>
      <div v-if="mode === 'terrain'" class="ctrl-grp slice-grp">
        <label class="ctrl-lbl">Y 切片 Row {{ sliceRow }}</label>
        <input
          v-model.number="sliceRow"
          type="range"
          min="0"
          :max="Math.max(1, gridH - 1)"
          step="1"
          class="s3d-slider"
        />
        <canvas ref="sparkCanvasEl" width="180" height="32" class="slice-spark" />
      </div>
      <div v-else class="ctrl-grp legend-grp">
        <span class="leg-item"><i class="dot metal" />金属本体</span>
        <span class="leg-item"><i class="dot red" />缺损/异物凸起</span>
        <span class="leg-item"><i class="dot gold" />模板黄金轮廓</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import {
  attachOrbitDrag,
  createMetrologyStage,
  decodeHeatmapB64,
  disposeThreeStage,
  evalEnergyColor,
} from "../utils/threeHelper";

const props = defineProps({
  mode: { type: String, default: "terrain" }, // 'terrain' | 'relief'
  viz3d: { type: Object, default: null },
  boardHeatmapUrl: { type: String, default: "" },
  status: { type: String, default: "OK" },
  reason: { type: String, default: "PASS" },
  defectCount: { type: Number, default: 0 },
  cycleMs: { type: Number, default: 0 },
});

const simPresets = [
  { key: "scratch", label: "scratch" },
  { key: "bent", label: "bent" },
  { key: "color", label: "color" },
  { key: "flip", label: "flip" },
  { key: "good", label: "good" },
];

const stageEl = ref(null);
const fallbackCanvasEl = ref(null);
const sparkCanvasEl = ref(null);

const presetKey = ref(props.viz3d || props.boardHeatmapUrl ? "live" : "scratch");
const simData = ref(null);
const sidecarData = ref(null);
const thresh = ref(0.45);
const zScale = ref(1.25);
const sliceRow = ref(14);
const autoSpin = ref(false);
const webglFailed = ref(false);

let renderer = null;
let scene = null;
let camera = null;
let orbit = null;
let contentGroup = null;
let rafId = 0;
let resizeObs = null;

const hasPrimaryInput = computed(() => Boolean(props.viz3d || sidecarData.value));

watch(
  () => props.boardHeatmapUrl,
  async (url) => {
    sidecarData.value = null;
    if (!url) return;
    try {
      const resp = await fetch(url);
      if (resp.ok) {
        const j = await resp.json();
        const arr = decodeHeatmapB64(j.b64);
        const shape = Array.isArray(j.shape) ? j.shape : [28, 28];
        if (arr && arr.length === shape[0] * shape[1]) {
          sidecarData.value = {
            gw: shape[1],
            gh: shape[0],
            energyGrid: Array.from(arr),
            grayGrid: Array.from(arr, (v) => 0.35 + v * 0.55),
            partMaskGrid: Array.from(arr, (v) => (v > 0.08 ? 1 : 0)),
            tplMaskGrid: null,
            missingMaskGrid: null,
            maxEnergy: Math.max(...arr),
            source: "board_sidecar",
            predLabel: j.ai_label || "",
            predSubtype: j.ai_subtype || "",
          };
          presetKey.value = "live";
          rebuildGeometry();
        }
      }
    } catch {
      /* optional sidecar */
    }
  },
  { immediate: true }
);

watch(
  () => props.viz3d,
  (val) => {
    if (val && presetKey.value === "live") {
      rebuildGeometry();
    } else if (val && !simData.value) {
      presetKey.value = "live";
      rebuildGeometry();
    }
  }
);

async function ensureSimData() {
  if (simData.value) return simData.value;
  try {
    const resp = await fetch("/sim_heatmaps_3d.json");
    if (resp.ok) {
      simData.value = await resp.json();
      if (simData.value?.threshold) {
        thresh.value = Number(simData.value.threshold);
      }
    }
  } catch {
    /* ignore */
  }
  return simData.value;
}

const activeGrid = computed(() => {
  if (presetKey.value === "live") {
    if (sidecarData.value) return sidecarData.value;
    if (props.viz3d) return props.viz3d;
  }
  const item = simData.value?.items?.[presetKey.value];
  if (item && Array.isArray(item.heatmap)) {
    const gh = item.shape?.[0] || item.heatmap.length;
    const gw = item.shape?.[1] || item.heatmap[0]?.length || 28;
    const energyGrid = [];
    const grayGrid = [];
    const partMaskGrid = [];
    const missingMaskGrid = [];
    for (let y = 0; y < gh; y++) {
      for (let x = 0; x < gw; x++) {
        const e = Number(item.heatmap[y]?.[x] ?? 0);
        const gt = Number(item.gtmask?.[y]?.[x] ?? 0);
        energyGrid.push(e);
        grayGrid.push(gt > 0 ? 0.85 : 0.42 + e * 0.35);
        partMaskGrid.push(e > 0.08 || gt > 0 ? 1 : 0);
        missingMaskGrid.push(gt > 0.3 || e >= thresh.value ? 1 : 0);
      }
    }
    return {
      gw,
      gh,
      energyGrid,
      grayGrid,
      partMaskGrid,
      tplMaskGrid: null,
      missingMaskGrid,
      maxEnergy: item.max_score ?? Math.max(...energyGrid),
      source: "nncase_int8",
      predLabel: item.pred_label,
      predSubtype: item.pred_subtype,
      predConf: item.pred_conf,
    };
  }
  // Safe fallback synthetic wave if json still loading
  const gw = 28;
  const gh = 28;
  const energyGrid = new Array(gw * gh).fill(0).map((_, idx) => {
    const gx = (idx % gw) / gw - 0.5;
    const gy = Math.floor(idx / gw) / gh - 0.5;
    return Number((Math.exp(-(gx * gx + gy * gy) * 14) * 0.72).toFixed(3));
  });
  return {
    gw,
    gh,
    energyGrid,
    grayGrid: energyGrid,
    partMaskGrid: energyGrid.map((v) => (v > 0.15 ? 1 : 0)),
    tplMaskGrid: null,
    missingMaskGrid: energyGrid.map((v) => (v > 0.45 ? 1 : 0)),
    maxEnergy: 0.72,
    source: "init",
  };
});

const gridW = computed(() => activeGrid.value?.gw || 28);
const gridH = computed(() => activeGrid.value?.gh || 28);

const activeSourceLabel = computed(() => {
  const src = activeGrid.value?.source;
  if (src === "onnx_wasm_tritask") return `Web ONNX WASM 实时神经热图 (28×28 → ${gridW.value}×${gridH.value})`;
  if (src === "board_sidecar") return "板端 NPU 真机 28×28 热图侧车流";
  if (src === "nncase_int8") return `nncase 2.9.0 INT8 Simulator (${presetKey.value})`;
  if (src === "archive_reconstruct") return "存档图像反演 3D 表面场 (64×48)";
  return `实时工作台 ROI 拓扑 (${gridW.value}×${gridH.value})`;
});

const activeStats = computed(() => {
  const g = activeGrid.value;
  if (!g) return { maxScore: null, predText: "", isNg: false };
  const maxScore = g.maxEnergy ?? Math.max(...(g.energyGrid || [0]));
  if (g.predLabel) {
    const conf = g.predConf != null ? ` ${(g.predConf * 100).toFixed(1)}%` : "";
    return {
      maxScore,
      predText: `${g.predLabel} / ${g.predSubtype || ""}${conf}`,
      isNg: g.predLabel !== "good" && g.predLabel !== "OK" && g.predLabel !== "AI_PASS",
    };
  }
  return {
    maxScore,
    predText: `${props.status} (${props.reason || "PASS"})`,
    isNg: props.status === "NG",
  };
});

async function selectSource(key) {
  presetKey.value = key;
  if (key !== "live") await ensureSimData();
  sliceRow.value = Math.floor((gridH.value || 28) / 2);
  rebuildGeometry();
}

function toggleSpin() {
  autoSpin.value = !autoSpin.value;
  if (orbit) orbit.setAutoSpin(autoSpin.value);
}

function resetCam() {
  if (orbit) {
    orbit.reset(props.mode === "relief" ? [0.2, 3.3, 4.0] : [0, 2.9, 4.3], [0, 0.25, 0]);
  }
}

function drawSliceSparkline() {
  const cv = sparkCanvasEl.value;
  const g = activeGrid.value;
  if (!cv || !g) return;
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  const w = cv.width;
  const h = cv.height;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#f8fafc";
  ctx.fillRect(0, 0, w, h);

  const row = Math.max(0, Math.min(g.gh - 1, sliceRow.value));
  const thY = h - Math.max(0, Math.min(1, thresh.value)) * (h - 6) - 3;
  ctx.strokeStyle = "#dc2626";
  ctx.setLineDash([3, 2]);
  ctx.beginPath();
  ctx.moveTo(0, thY);
  ctx.lineTo(w, thY);
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.strokeStyle = "#0284c7";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  for (let x = 0; x < g.gw; x++) {
    const val = g.energyGrid[row * g.gw + x] || 0;
    const px = (x / Math.max(1, g.gw - 1)) * w;
    const py = h - Math.max(0, Math.min(1, val)) * (h - 6) - 3;
    if (x === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
  ctx.stroke();
}

function clearContentGroup() {
  if (!contentGroup) return;
  const toRemove = [...contentGroup.children];
  for (const obj of toRemove) {
    contentGroup.remove(obj);
    if (obj.geometry) obj.geometry.dispose();
    if (obj.material) {
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const m of mats) m.dispose();
    }
  }
}

function buildTerrainScene(g) {
  const gw = g.gw;
  const gh = g.gh;
  const planeW = 4.0;
  const planeD = 3.0 * (gh / gw > 0.9 ? 1.15 : 1.0);
  const maxH = 1.35 * zScale.value;

  const geom = new THREE.PlaneGeometry(planeW, planeD, gw - 1, gh - 1);
  geom.rotateX(-Math.PI / 2);
  const pos = geom.attributes.position;
  const colors = new Float32Array(pos.count * 3);

  for (let i = 0; i < pos.count; i++) {
    const gx = i % gw;
    const gy = Math.floor(i / gw);
    const val = g.energyGrid[gy * gw + gx] || 0;
    pos.setY(i, val * maxH);
    const [r, gr, b] = evalEnergyColor(val, thresh.value);
    colors[i * 3] = r;
    colors[i * 3 + 1] = gr;
    colors[i * 3 + 2] = b;
  }
  geom.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  geom.computeVertexNormals();

  const mat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.38,
    metalness: 0.12,
    side: THREE.DoubleSide,
  });
  contentGroup.add(new THREE.Mesh(geom, mat));

  const wireMat = new THREE.MeshBasicMaterial({
    color: 0x0f172a,
    wireframe: true,
    transparent: true,
    opacity: 0.1,
  });
  contentGroup.add(new THREE.Mesh(geom, wireMat));

  // Translucent threshold cut plane
  const thY = thresh.value * maxH;
  const thPlaneGeom = new THREE.PlaneGeometry(planeW, planeD);
  thPlaneGeom.rotateX(-Math.PI / 2);
  const thPlaneMat = new THREE.MeshBasicMaterial({
    color: 0xdc2626,
    transparent: true,
    opacity: 0.18,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const thMesh = new THREE.Mesh(thPlaneGeom, thPlaneMat);
  thMesh.position.y = thY;
  contentGroup.add(thMesh);

  const thEdges = new THREE.EdgesGeometry(thPlaneGeom);
  const thLine = new THREE.LineSegments(thEdges, new THREE.LineBasicMaterial({ color: 0xdc2626 }));
  thLine.position.y = thY;
  contentGroup.add(thLine);

  // Active Y-slice glowing ribbon
  const row = Math.max(0, Math.min(gh - 1, sliceRow.value));
  const slicePts = [];
  for (let gx = 0; gx < gw; gx++) {
    const vx = (gx / Math.max(1, gw - 1) - 0.5) * planeW;
    const vz = (row / Math.max(1, gh - 1) - 0.5) * planeD;
    const vy = (g.energyGrid[row * gw + gx] || 0) * maxH + 0.02;
    slicePts.push(new THREE.Vector3(vx, vy, vz));
  }
  const sliceGeom = new THREE.BufferGeometry().setFromPoints(slicePts);
  contentGroup.add(new THREE.Line(sliceGeom, new THREE.LineBasicMaterial({ color: 0x06b6d4 })));
}

function buildReliefScene(g) {
  const gw = g.gw;
  const gh = g.gh;
  const spanX = 4.0;
  const spanZ = 3.0 * (gh / gw > 0.9 ? 1.15 : 1.0);
  const cellW = (spanX / gw) * 0.9;
  const cellD = (spanZ / gh) * 0.9;

  const boxGeom = new THREE.BoxGeometry(cellW, 1, cellD);
  const metalPts = [];
  const defectPts = [];
  const goldPts = [];
  const dummy = new THREE.Object3D();

  for (let gy = 0; gy < gh; gy++) {
    for (let gx = 0; gx < gw; gx++) {
      const idx = gy * gw + gx;
      const e = g.energyGrid[idx] || 0;
      const gray = g.grayGrid?.[idx] ?? 0.5;
      const isPart = g.partMaskGrid ? g.partMaskGrid[idx] > 0 : e > 0.08;
      const isMiss = g.missingMaskGrid ? g.missingMaskGrid[idx] > 0 : e >= thresh.value;
      const isTpl = g.tplMaskGrid ? g.tplMaskGrid[idx] > 0 : false;
      const px = (gx / Math.max(1, gw - 1) - 0.5) * spanX;
      const pz = (gy / Math.max(1, gh - 1) - 0.5) * spanZ;

      if (isPart) {
        const h = Math.max(0.08, (0.18 + gray * 0.38) * zScale.value);
        metalPts.push({ px, pz, h, shade: 0.48 + gray * 0.42 });
      }
      if (isMiss && (e >= thresh.value * 0.85 || g.missingMaskGrid?.[idx] > 0)) {
        const dh = Math.max(0.18, (0.45 + e * 0.85) * zScale.value);
        defectPts.push({ px, pz, h: dh });
      }
      if (isTpl) {
        // Outline golden template edge cells
        const nL = gx > 0 ? g.tplMaskGrid[idx - 1] : 0;
        const nR = gx < gw - 1 ? g.tplMaskGrid[idx + 1] : 0;
        const nU = gy > 0 ? g.tplMaskGrid[idx - gw] : 0;
        const nD = gy < gh - 1 ? g.tplMaskGrid[idx + gw] : 0;
        if (!nL || !nR || !nU || !nD) {
          goldPts.push({ px, pz, h: 0.62 * zScale.value });
        }
      }
    }
  }

  if (metalPts.length > 0) {
    const metalMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 0.3,
      metalness: 0.68,
    });
    const inst = new THREE.InstancedMesh(boxGeom, metalMat, metalPts.length);
    const col = new THREE.Color();
    metalPts.forEach((p, i) => {
      dummy.position.set(p.px, p.h * 0.5, p.pz);
      dummy.scale.set(1, p.h, 1);
      dummy.updateMatrix();
      inst.setMatrixAt(i, dummy.matrix);
      col.setRGB(p.shade * 0.82, p.shade * 0.88, p.shade * 0.96);
      inst.setColorAt(i, col);
    });
    inst.instanceMatrix.needsUpdate = true;
    if (inst.instanceColor) inst.instanceColor.needsUpdate = true;
    contentGroup.add(inst);
  }

  if (defectPts.length > 0) {
    const defMat = new THREE.MeshStandardMaterial({
      color: 0xef4444,
      emissive: 0x991b1b,
      emissiveIntensity: 0.45,
      roughness: 0.35,
      metalness: 0.15,
    });
    const inst = new THREE.InstancedMesh(boxGeom, defMat, defectPts.length);
    defectPts.forEach((p, i) => {
      dummy.position.set(p.px, p.h * 0.5 + 0.02, p.pz);
      dummy.scale.set(0.95, p.h, 0.95);
      dummy.updateMatrix();
      inst.setMatrixAt(i, dummy.matrix);
    });
    inst.instanceMatrix.needsUpdate = true;
    contentGroup.add(inst);
  }

  if (goldPts.length > 0) {
    const goldMat = new THREE.MeshBasicMaterial({
      color: 0xf59e0b,
      transparent: true,
      opacity: 0.85,
    });
    const inst = new THREE.InstancedMesh(boxGeom, goldMat, goldPts.length);
    goldPts.forEach((p, i) => {
      dummy.position.set(p.px, p.h, p.pz);
      dummy.scale.set(0.55, 0.05, 0.55);
      dummy.updateMatrix();
      inst.setMatrixAt(i, dummy.matrix);
    });
    inst.instanceMatrix.needsUpdate = true;
    contentGroup.add(inst);
  }

  if (!metalPts.length && !defectPts.length) {
    boxGeom.dispose();
  }
}

function drawCanvas2DFallback(g) {
  const cv = fallbackCanvasEl.value;
  if (!cv || !g || !stageEl.value) return;
  cv.width = stageEl.value.clientWidth || 640;
  cv.height = stageEl.value.clientHeight || 400;
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  ctx.fillStyle = "#f1f5f9";
  ctx.fillRect(0, 0, cv.width, cv.height);

  const cx = cv.width * 0.5;
  const cy = cv.height * 0.58;
  const isoX = (cv.width * 0.36) / g.gw;
  const isoY = (cv.height * 0.22) / g.gh;
  for (let gy = 0; gy < g.gh; gy++) {
    for (let gx = 0; gx < g.gw; gx++) {
      const idx = gy * g.gw + gx;
      const e = g.energyGrid[idx] || 0;
      const sx = cx + (gx - gy) * isoX;
      const sy = cy + (gx + gy - g.gh) * isoY - e * 65 * zScale.value;
      const [r, gr, b] = evalEnergyColor(e, thresh.value);
      ctx.fillStyle = `rgb(${Math.round(r * 255)}, ${Math.round(gr * 255)}, ${Math.round(b * 255)})`;
      ctx.fillRect(sx - 3, sy - 3, 6, 6 + e * 18);
    }
  }
}

function rebuildGeometry() {
  const g = activeGrid.value;
  if (!g) return;
  if (sliceRow.value >= g.gh) sliceRow.value = Math.floor(g.gh / 2);
  nextTick(drawSliceSparkline);

  if (webglFailed.value) {
    nextTick(() => drawCanvas2DFallback(g));
    return;
  }
  if (!scene || !contentGroup) return;
  clearContentGroup();
  if (props.mode === "relief") buildReliefScene(g);
  else buildTerrainScene(g);
}

watch([() => props.mode, thresh, zScale, sliceRow], () => {
  rebuildGeometry();
});

onMounted(async () => {
  await ensureSimData();
  await nextTick();
  const el = stageEl.value;
  if (!el) return;
  try {
    const res = createMetrologyStage(el, {
      bgHex: 0xf1f5f9,
      fov: 42,
      camPos: props.mode === "relief" ? [0.2, 3.3, 4.0] : [0, 2.9, 4.3],
    });
    renderer = res.renderer;
    scene = res.scene;
    camera = res.camera;

    const grid = new THREE.GridHelper(5.2, 20, 0x94a3b8, 0xdbeafe);
    grid.position.y = -0.01;
    scene.add(grid);

    contentGroup = new THREE.Group();
    scene.add(contentGroup);

    orbit = attachOrbitDrag(renderer.domElement, camera, new THREE.Vector3(0, 0.25, 0), {
      minDist: 1.8,
      maxDist: 10.5,
      autoSpin: autoSpin.value,
    });

    resizeObs = new ResizeObserver(() => {
      if (!renderer || !camera || !el) return;
      const w = Math.max(320, el.clientWidth);
      const h = Math.max(240, el.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObs.observe(el);

    rebuildGeometry();
    const tick = () => {
      rafId = requestAnimationFrame(tick);
      if (orbit) orbit.update(0.016);
      if (renderer && scene && camera) renderer.render(scene, camera);
    };
    tick();
  } catch {
    webglFailed.value = true;
    rebuildGeometry();
  }
});

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId);
  if (resizeObs) resizeObs.disconnect();
  if (orbit) orbit.detach();
  disposeThreeStage(renderer, scene, stageEl.value);
  renderer = null;
  scene = null;
  camera = null;
});
</script>

<style scoped>
.s3d-shell {
  width: 100%;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  overflow: hidden;
}

.s3d-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  background: #f4f7fc;
  border-bottom: 1px solid #d5dfee;
}

.s3d-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.s3d-badge {
  background: #1d4ed8;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
}

.s3d-source-meta {
  font-size: 12px;
  font-weight: 600;
  color: #1e293b;
}

.s3d-metric {
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #475569;
  padding: 1px 6px;
  background: #ffffff;
  border: 1px solid #d5dfee;
  border-radius: 2px;
}

.s3d-metric b.ok { color: #059669; }
.s3d-metric b.ng { color: #dc2626; }

.s3d-presets {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.preset-chip {
  height: 24px;
  padding: 0 8px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #ffffff;
  color: #334155;
  font-family: var(--font-num);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.preset-chip.active {
  background: #1d4ed8;
  border-color: #1d4ed8;
  color: #ffffff;
}

.s3d-viewport {
  position: relative;
  width: 100%;
  height: 410px;
  background: #f1f5f9;
}

.s3d-fallback-canvas {
  width: 100%;
  height: 100%;
  display: block;
}

.s3d-hud-tl {
  position: absolute;
  top: 8px;
  left: 10px;
  display: flex;
  gap: 6px;
  pointer-events: none;
  font-size: 11px;
  color: #475569;
  background: rgba(255, 255, 255, 0.86);
  padding: 2px 8px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
}

.fallback-pill {
  color: #b91c1c;
  font-weight: 700;
}

.s3d-hud-tr {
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

.s3d-bottom-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 7px 10px;
  background: #f8fafc;
  border-top: 1px solid #d5dfee;
}

.ctrl-grp {
  display: flex;
  align-items: center;
  gap: 6px;
}

.ctrl-lbl {
  font-family: var(--font-num);
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
}

.s3d-slider {
  width: 96px;
  accent-color: #1d4ed8;
}

.slice-spark {
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #ffffff;
}

.legend-grp {
  gap: 12px;
  font-size: 11.5px;
  color: #334155;
}

.leg-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  display: inline-block;
}
.dot.metal { background: #64748b; }
.dot.red { background: #ef4444; }
.dot.gold { background: #f59e0b; }
</style>
