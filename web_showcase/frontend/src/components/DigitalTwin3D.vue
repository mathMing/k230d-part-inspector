<template>
  <div class="twin-shell">
    <div class="twin-topbar">
      <div class="twin-left">
        <span class="twin-badge">DNK230D 3D 数字孪生工位</span>
        <span class="twin-pill" :class="status === 'NG' ? 'ng' : 'ok'">
          {{ status }} · {{ reason || "PASS" }}
        </span>
        <span class="twin-meta">
          位姿 Δ({{ Number(poseDx || 0).toFixed(1) }}, {{ Number(poseDy || 0).toFixed(1) }})px · θ {{ Number(poseDeg || 0).toFixed(1) }}°
        </span>
      </div>
      <div class="twin-actions">
        <button type="button" class="twin-btn" :class="{ active: showGhostAlign }" @click="showGhostAlign = !showGhostAlign">
          主轴配准虚影
        </button>
        <button type="button" class="twin-btn danger" @click="triggerAirJet('手动气阀点检脉冲')">
          触发 GPIO42 气阀剔除
        </button>
      </div>
    </div>

    <div ref="stageEl" class="twin-viewport">
      <canvas v-if="webglFailed" ref="fallbackCanvasEl" class="twin-fallback" />
      <div class="twin-hint">
        点击任意硬件组件（镜头 / 算力板 / 屏幕 / 气阀 / 工件）查看引脚与实时遥测 · 拖拽旋转 · 滚轮缩放
      </div>

      <div v-if="selectedModule" class="inspector-card">
        <div class="ic-head">
          <span class="ic-title">{{ selectedModule.title }}</span>
          <button type="button" class="ic-close" @click="selectedModule = null">×</button>
        </div>
        <div class="ic-sub">{{ selectedModule.spec }}</div>
        <div class="ic-rows">
          <div v-for="row in selectedModule.rows" :key="row[0]" class="ic-row">
            <span>{{ row[0] }}</span>
            <b>{{ row[1] }}</b>
          </div>
        </div>
      </div>

      <div v-if="jetFlashText" class="jet-banner">{{ jetFlashText }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as THREE from "three";
import { attachOrbitDrag, createMetrologyStage, disposeThreeStage } from "../utils/threeHelper";

const props = defineProps({
  status: { type: String, default: "OK" },
  reason: { type: String, default: "PASS" },
  poseDx: { type: Number, default: 0 },
  poseDy: { type: Number, default: 0 },
  poseDeg: { type: Number, default: 0 },
  cycleMs: { type: Number, default: 18.4 },
  aiLabel: { type: String, default: "" },
  aiSubtype: { type: String, default: "" },
  anomalyScore: { type: Number, default: 0 },
  plcEnabled: { type: Boolean, default: true },
  aiEnabled: { type: Boolean, default: true },
  activeModel: { type: String, default: "tritask" },
});

const stageEl = ref(null);
const fallbackCanvasEl = ref(null);
const showGhostAlign = ref(true);
const selectedModule = ref(null);
const jetFlashText = ref("");
const webglFailed = ref(false);

let renderer = null;
let scene = null;
let camera = null;
let orbit = null;
let resizeObs = null;
let rafId = 0;

let workPartGroup = null;
let ghostPartMesh = null;
let jetParticles = null;
let jetVel = [];
let jetTimer = 0;
let okLampMat = null;
let ngLampMat = null;
let beltStripes = [];
let lcdCtx = null;
let lcdTex = null;

const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
const pickables = [];

const moduleCatalog = computed(() => ({
  camera: {
    title: "GC2093 光学成像模组 + 环形补光",
    spec: "MIPI CSI-2 · CH0 RGB565 (1280×960) + CH1 RGB888 (224×224)",
    rows: [
      ["视野视锥", "固定工作距 185 mm"],
      ["位姿对齐", props.poseDeg ? `${props.poseDeg.toFixed(1)}° 补偿` : "中心对齐"],
      ["曝光模式", "工位环形漫射 LED"],
    ],
  },
  board: {
    title: "正点原子 DNK230D 核心板 (K230D)",
    spec: "RISC-V 双核 + 1 TOPS KPU (nncase 2.9.0 INT8)",
    rows: [
      ["当前推理模型", props.activeModel.toUpperCase()],
      ["AI 引擎状态", props.aiEnabled ? "ENABLED" : "BYPASSED"],
      ["单帧端到端耗时", `${Number(props.cycleMs || 0).toFixed(1)} ms`],
    ],
  },
  lcd: {
    title: "ST7701 现场工业 HUD 显示屏",
    spec: "800×480 @ 60Hz · 实时叠加轮廓与 AI 分数",
    rows: [
      ["判定结果", props.status],
      ["缺陷分类", `${props.aiLabel || props.status} ${props.aiSubtype ? "/ " + props.aiSubtype : ""}`],
      ["异常分数", Number(props.anomalyScore || 0).toFixed(3)],
    ],
  },
  valve: {
    title: "PLC 隔离输出与 GPIO42 气动剔除阀",
    spec: "GPIO42 剔除脉冲 (120 ms) · GPIO43 良品绿灯 · GPIO44 告警",
    rows: [
      ["PLC 联锁", props.plcEnabled ? "ARMED (自动触发)" : "MANUAL"],
      ["当前状态", props.status === "NG" ? "触发剔除气流" : "待机保持"],
      ["最近原因", props.reason || "PASS"],
    ],
  },
  part: {
    title: "传送带在线检测金属工件",
    spec: "PCA 质心主轴 2D->3D 位姿映射",
    rows: [
      ["质心偏移 X/Y", `${Number(props.poseDx || 0).toFixed(1)} / ${Number(props.poseDy || 0).toFixed(1)} px`],
      ["主轴偏角 θ", `${Number(props.poseDeg || 0).toFixed(1)}°`],
      ["综合判别", `${props.status} (${props.reason || "PASS"})`],
    ],
  },
}));

function refreshLcdCanvas() {
  if (!lcdCtx || !lcdTex) return;
  lcdCtx.fillStyle = "#0f172a";
  lcdCtx.fillRect(0, 0, 256, 160);
  lcdCtx.fillStyle = props.status === "NG" ? "#dc2626" : "#059669";
  lcdCtx.fillRect(0, 0, 256, 36);
  lcdCtx.fillStyle = "#ffffff";
  lcdCtx.font = "bold 20px monospace";
  lcdCtx.fillText(`${props.status} · ${props.reason || "PASS"}`, 12, 25);

  lcdCtx.fillStyle = "#93c5fd";
  lcdCtx.font = "15px monospace";
  lcdCtx.fillText(`MODEL: ${props.activeModel.toUpperCase()} INT8`, 12, 66);
  lcdCtx.fillText(`CYCLE: ${Number(props.cycleMs || 0).toFixed(1)} ms`, 12, 92);
  lcdCtx.fillText(`POSE : ${Number(props.poseDeg || 0).toFixed(1)} deg`, 12, 118);
  lcdCtx.fillText(`ANOM : ${Number(props.anomalyScore || 0).toFixed(3)}`, 12, 144);
  lcdTex.needsUpdate = true;
}

function triggerAirJet(msgText = "GPIO42 触发气动脉冲剔除") {
  jetTimer = 1.1;
  jetFlashText.value = msgText;
  if (jetParticles) {
    jetParticles.visible = true;
    const posAttr = jetParticles.geometry.attributes.position;
    for (let i = 0; i < posAttr.count; i++) {
      posAttr.setXYZ(i, (Math.random() - 0.5) * 0.08, 0.32 + (Math.random() - 0.5) * 0.08, 1.05);
      jetVel[i] = new THREE.Vector3(
        (Math.random() - 0.5) * 0.4,
        (Math.random() - 0.3) * 0.35,
        -2.6 - Math.random() * 1.6
      );
    }
    posAttr.needsUpdate = true;
  }
  setTimeout(() => {
    if (jetFlashText.value === msgText) jetFlashText.value = "";
  }, 1500);
}

watch(
  () => [props.status, props.reason, props.cycleMs, props.poseDeg, props.anomalyScore, props.activeModel],
  ([newStatus], [oldStatus]) => {
    refreshLcdCanvas();
    if (okLampMat && ngLampMat) {
      okLampMat.emissiveIntensity = newStatus === "OK" ? 1.0 : 0.12;
      ngLampMat.emissiveIntensity = newStatus === "NG" ? 1.2 : 0.1;
    }
    if (newStatus === "NG" && oldStatus !== "NG" && props.plcEnabled) {
      triggerAirJet(`自动联锁: GPIO42 气阀已剔除 (${props.reason || "NG"})`);
    }
  }
);

watch(showGhostAlign, (v) => {
  if (ghostPartMesh) ghostPartMesh.visible = v;
});

function buildHardwareStation() {
  // Base plinth
  const base = new THREE.Mesh(
    new THREE.BoxGeometry(5.2, 0.14, 2.8),
    new THREE.MeshStandardMaterial({ color: 0xe2e8f0, metalness: 0.25, roughness: 0.65 })
  );
  base.position.y = -0.07;
  scene.add(base);

  // Conveyor belt deck
  const belt = new THREE.Mesh(
    new THREE.BoxGeometry(4.8, 0.18, 1.35),
    new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.78, metalness: 0.1 })
  );
  belt.position.y = 0.09;
  scene.add(belt);

  // Belt moving cleats
  const stripeGeo = new THREE.BoxGeometry(0.04, 0.02, 1.28);
  const stripeMat = new THREE.MeshBasicMaterial({ color: 0x64748b });
  for (let i = -8; i <= 8; i++) {
    const s = new THREE.Mesh(stripeGeo, stripeMat);
    s.position.set(i * 0.28, 0.185, 0);
    scene.add(s);
    beltStripes.push(s);
  }

  // Side steel rails
  const railMat = new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.75, roughness: 0.3 });
  [-0.72, 0.72].forEach((rz) => {
    const rail = new THREE.Mesh(new THREE.BoxGeometry(4.8, 0.26, 0.07), railMat);
    rail.position.set(0, 0.14, rz);
    scene.add(rail);
  });

  // Aluminum gantry columns + bridge
  const colGeo = new THREE.BoxGeometry(0.14, 2.45, 0.14);
  [-1.05, 1.05].forEach((gx) => {
    const col = new THREE.Mesh(colGeo, railMat);
    col.position.set(gx, 1.22, -0.78);
    scene.add(col);
  });
  const bridge = new THREE.Mesh(new THREE.BoxGeometry(2.35, 0.14, 0.26), railMat);
  bridge.position.set(0, 2.38, -0.78);
  scene.add(bridge);

  const arm = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.12, 0.92), railMat);
  arm.position.set(0, 2.38, -0.35);
  scene.add(arm);

  // Camera + Ring light
  const camBody = new THREE.Mesh(
    new THREE.BoxGeometry(0.38, 0.34, 0.38),
    new THREE.MeshStandardMaterial({ color: 0x1e293b, metalness: 0.55, roughness: 0.35 })
  );
  camBody.position.set(0, 2.15, 0);
  camBody.userData.pickKey = "camera";
  scene.add(camBody);
  pickables.push(camBody);

  const ringLight = new THREE.Mesh(
    new THREE.TorusGeometry(0.26, 0.035, 12, 32),
    new THREE.MeshStandardMaterial({ color: 0xf8fafc, emissive: 0xbae6fd, emissiveIntensity: 0.9 })
  );
  ringLight.rotation.x = Math.PI / 2;
  ringLight.position.set(0, 1.94, 0);
  ringLight.userData.pickKey = "camera";
  scene.add(ringLight);
  pickables.push(ringLight);

  // Translucent blue optical FOV frustum
  const frustumGeom = new THREE.ConeGeometry(0.88, 1.72, 4, 1, true);
  frustumGeom.rotateY(Math.PI / 4);
  const frustumMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.11,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  const frustum = new THREE.Mesh(frustumGeom, frustumMat);
  frustum.position.set(0, 1.07, 0);
  scene.add(frustum);

  const frustumWire = new THREE.LineSegments(
    new THREE.EdgesGeometry(frustumGeom),
    new THREE.LineBasicMaterial({ color: 0x0284c7, transparent: true, opacity: 0.4 })
  );
  frustumWire.position.copy(frustum.position);
  scene.add(frustumWire);

  // DNK230D Mainboard + ST7701 LCD HUD on right column
  const pcb = new THREE.Mesh(
    new THREE.BoxGeometry(0.9, 0.55, 0.08),
    new THREE.MeshStandardMaterial({ color: 0x1d4ed8, roughness: 0.45, metalness: 0.2 })
  );
  pcb.position.set(1.55, 1.32, -0.58);
  pcb.rotation.y = -0.35;
  pcb.userData.pickKey = "board";
  scene.add(pcb);
  pickables.push(pcb);

  const lcdCanvas = document.createElement("canvas");
  lcdCanvas.width = 256;
  lcdCanvas.height = 160;
  lcdCtx = lcdCanvas.getContext("2d");
  lcdTex = new THREE.CanvasTexture(lcdCanvas);
  refreshLcdCanvas();

  const lcdScreen = new THREE.Mesh(
    new THREE.BoxGeometry(0.82, 0.5, 0.04),
    [
      railMat,
      railMat,
      railMat,
      railMat,
      new THREE.MeshBasicMaterial({ map: lcdTex }),
      railMat,
    ]
  );
  lcdScreen.position.set(1.55, 1.98, -0.45);
  lcdScreen.rotation.y = -0.35;
  lcdScreen.userData.pickKey = "lcd";
  scene.add(lcdScreen);
  pickables.push(lcdScreen);

  // Signal tower lights (GPIO43 OK / GPIO44 NG)
  okLampMat = new THREE.MeshStandardMaterial({
    color: 0x10b981,
    emissive: 0x10b981,
    emissiveIntensity: props.status === "OK" ? 1.0 : 0.12,
  });
  ngLampMat = new THREE.MeshStandardMaterial({
    color: 0xef4444,
    emissive: 0xef4444,
    emissiveIntensity: props.status === "NG" ? 1.2 : 0.1,
  });
  const okLamp = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 0.12, 16), okLampMat);
  okLamp.position.set(-1.05, 2.55, -0.78);
  scene.add(okLamp);
  const ngLamp = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 0.12, 16), ngLampMat);
  ngLamp.position.set(-1.05, 2.68, -0.78);
  scene.add(ngLamp);

  // GPIO42 Pneumatic Air-Jet Nozzle
  const nozzle = new THREE.Mesh(
    new THREE.CylinderGeometry(0.06, 0.08, 0.36, 16),
    new THREE.MeshStandardMaterial({ color: 0x0284c7, metalness: 0.6, roughness: 0.25 })
  );
  nozzle.rotation.x = Math.PI / 2;
  nozzle.position.set(0, 0.32, 0.92);
  nozzle.userData.pickKey = "valve";
  scene.add(nozzle);
  pickables.push(nozzle);

  // Jet particle cloud
  const pCount = 48;
  const pPos = new Float32Array(pCount * 3);
  const pGeo = new THREE.BufferGeometry();
  pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
  jetParticles = new THREE.Points(
    pGeo,
    new THREE.PointsMaterial({ color: 0x38bdf8, size: 0.08, transparent: true, opacity: 0.85 })
  );
  jetParticles.visible = false;
  scene.add(jetParticles);

  // Principal-axis Ghost Reference Silhouette (centered at 0,0)
  const ghostGeom = new THREE.CylinderGeometry(0.32, 0.32, 0.15, 24);
  ghostPartMesh = new THREE.LineSegments(
    new THREE.EdgesGeometry(ghostGeom),
    new THREE.LineBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.85 })
  );
  ghostPartMesh.position.set(0, 0.27, 0);
  ghostPartMesh.visible = showGhostAlign.value;
  scene.add(ghostPartMesh);

  // Live Workpiece Group (metallic nut / washer geometry)
  workPartGroup = new THREE.Group();
  workPartGroup.position.set(0, 0.27, 0);
  const partBody = new THREE.Mesh(
    new THREE.CylinderGeometry(0.3, 0.3, 0.14, 6),
    new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.82, roughness: 0.22 })
  );
  partBody.userData.pickKey = "part";
  workPartGroup.add(partBody);
  pickables.push(partBody);

  const partNotch = new THREE.Mesh(
    new THREE.BoxGeometry(0.1, 0.16, 0.26),
    new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.65, roughness: 0.3 })
  );
  partNotch.position.set(0.16, 0.01, 0);
  partNotch.userData.pickKey = "part";
  workPartGroup.add(partNotch);
  pickables.push(partNotch);
  scene.add(workPartGroup);
}

function handleStageClick(e) {
  if (!renderer || !camera) return;
  const rect = renderer.domElement.getBoundingClientRect();
  pointerNdc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointerNdc, camera);
  const hits = raycaster.intersectObjects(pickables, false);
  if (hits.length > 0) {
    const key = hits[0].object.userData.pickKey;
    if (key && moduleCatalog.value[key]) {
      selectedModule.value = moduleCatalog.value[key];
    }
  }
}

function drawCanvas2DFallback() {
  const cv = fallbackCanvasEl.value;
  if (!cv || !stageEl.value) return;
  cv.width = stageEl.value.clientWidth || 640;
  cv.height = stageEl.value.clientHeight || 400;
  const ctx = cv.getContext("2d");
  if (!ctx) return;
  ctx.fillStyle = "#f1f5f9";
  ctx.fillRect(0, 0, cv.width, cv.height);
  const cx = cv.width / 2;
  const cy = cv.height / 2 + 30;
  ctx.fillStyle = "#334155";
  ctx.fillRect(cx - 180, cy - 26, 360, 52);
  ctx.fillStyle = "rgba(56,189,248,0.18)";
  ctx.beginPath();
  ctx.moveTo(cx - 18, cy - 120);
  ctx.lineTo(cx + 18, cy - 120);
  ctx.lineTo(cx + 80, cy);
  ctx.lineTo(cx - 80, cy);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = "#94a3b8";
  ctx.beginPath();
  ctx.arc(cx + Number(props.poseDx || 0) * 0.25, cy + Number(props.poseDy || 0) * 0.15, 22, 0, Math.PI * 2);
  ctx.fill();
}

onMounted(async () => {
  await nextTick();
  const el = stageEl.value;
  if (!el) return;
  try {
    const res = createMetrologyStage(el, {
      bgHex: 0xf1f5f9,
      fov: 40,
      camPos: [2.8, 2.55, 3.65],
    });
    renderer = res.renderer;
    scene = res.scene;
    camera = res.camera;

    const grid = new THREE.GridHelper(8, 24, 0xcbd5e1, 0xe2e8f0);
    grid.position.y = -0.145;
    scene.add(grid);

    buildHardwareStation();

    orbit = attachOrbitDrag(renderer.domElement, camera, new THREE.Vector3(0.2, 0.85, 0), {
      minDist: 2.2,
      maxDist: 10.0,
    });
    renderer.domElement.addEventListener("click", handleStageClick);

    resizeObs = new ResizeObserver(() => {
      if (!renderer || !camera || !el) return;
      const w = Math.max(320, el.clientWidth);
      const h = Math.max(260, el.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObs.observe(el);

    let lastT = performance.now();
    const tick = (now) => {
      rafId = requestAnimationFrame(tick);
      const dt = Math.min(0.05, (now - lastT) / 1000);
      lastT = now;

      // Belt cleat motion
      for (const s of beltStripes) {
        s.position.x += dt * 0.35;
        if (s.position.x > 2.35) s.position.x -= 4.7;
      }

      // Smooth workpiece pose response
      if (workPartGroup) {
        const tx = Math.max(-0.45, Math.min(0.45, Number(props.poseDx || 0) * 0.008));
        const tz = Math.max(-0.35, Math.min(0.35, Number(props.poseDy || 0) * 0.008));
        const trot = ((Number(props.poseDeg || 0) * Math.PI) / 180);
        workPartGroup.position.x += (tx - workPartGroup.position.x) * 0.16;
        workPartGroup.position.z += (tz - workPartGroup.position.z) * 0.16;
        workPartGroup.rotation.y += (trot - workPartGroup.rotation.y) * 0.16;
      }

      // Pneumatic air-jet burst
      if (jetTimer > 0 && jetParticles) {
        jetTimer -= dt;
        const posAttr = jetParticles.geometry.attributes.position;
        for (let i = 0; i < posAttr.count; i++) {
          const v = jetVel[i];
          if (v) {
            posAttr.setXYZ(
              i,
              posAttr.getX(i) + v.x * dt,
              posAttr.getY(i) + v.y * dt,
              posAttr.getZ(i) + v.z * dt
            );
          }
        }
        posAttr.needsUpdate = true;
        if (jetTimer <= 0) jetParticles.visible = false;
      }

      if (orbit) orbit.update(dt);
      if (renderer && scene && camera) renderer.render(scene, camera);
    };
    rafId = requestAnimationFrame(tick);
  } catch {
    webglFailed.value = true;
    nextTick(drawCanvas2DFallback);
  }
});

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId);
  if (resizeObs) resizeObs.disconnect();
  if (renderer?.domElement) renderer.domElement.removeEventListener("click", handleStageClick);
  if (orbit) orbit.detach();
  disposeThreeStage(renderer, scene, stageEl.value);
  renderer = null;
  scene = null;
  camera = null;
});
</script>

<style scoped>
.twin-shell {
  width: 100%;
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  overflow: hidden;
}

.twin-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 6px 10px;
  background: #f4f7fc;
  border-bottom: 1px solid #d5dfee;
}

.twin-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.twin-badge {
  background: #1d4ed8;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
}

.twin-pill {
  font-family: var(--font-num);
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 2px;
  color: #ffffff;
}
.twin-pill.ok { background: #059669; }
.twin-pill.ng { background: #dc2626; }

.twin-meta {
  font-family: var(--font-num);
  font-size: 11.5px;
  color: #334155;
}

.twin-actions {
  display: flex;
  gap: 6px;
}

.twin-btn {
  height: 24px;
  padding: 0 9px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
  background: #ffffff;
  color: #334155;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.twin-btn.active { background: #1d4ed8; border-color: #1d4ed8; color: #ffffff; }
.twin-btn.danger { background: #fff1f2; border-color: #fda4af; color: #b91c1c; }

.twin-viewport {
  position: relative;
  width: 100%;
  height: 440px;
  background: #f1f5f9;
}

.twin-fallback {
  width: 100%;
  height: 100%;
  display: block;
}

.twin-hint {
  position: absolute;
  bottom: 8px;
  left: 10px;
  pointer-events: none;
  font-size: 11px;
  color: #475569;
  background: rgba(255, 255, 255, 0.88);
  padding: 2px 8px;
  border: 1px solid #cbd7ea;
  border-radius: 2px;
}

.inspector-card {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 245px;
  background: rgba(255, 255, 255, 0.96);
  border: 1px solid #93c5fd;
  border-radius: 2px;
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.12);
  padding: 8px 10px;
}

.ic-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 3px;
}

.ic-title {
  font-size: 12px;
  font-weight: 700;
  color: #1d4ed8;
}

.ic-close {
  border: none;
  background: transparent;
  font-size: 15px;
  color: #64748b;
  cursor: pointer;
}

.ic-sub {
  font-family: var(--font-num);
  font-size: 10.5px;
  color: #64748b;
  padding-bottom: 5px;
  border-bottom: 1px solid #e2e8f0;
  margin-bottom: 5px;
}

.ic-rows {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.ic-row {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: #334155;
}

.ic-row b {
  font-family: var(--font-num);
  color: #0f172a;
}

.jet-banner {
  position: absolute;
  top: 10px;
  left: 10px;
  background: #dc2626;
  color: #ffffff;
  font-size: 11.5px;
  font-weight: 700;
  padding: 3px 9px;
  border-radius: 2px;
}
</style>
