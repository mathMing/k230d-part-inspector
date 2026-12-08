import * as THREE from "three";

/**
 * 为蓝白精密量测工作台构建统一的 Three.js 浅色工作室场景与渲染器。
 */
export function createMetrologyStage(container, { bgHex = 0xf1f5f9, fov = 42, camPos = [0, 3.2, 4.4] } = {}) {
  const width = Math.max(320, container.clientWidth || 640);
  const height = Math.max(240, container.clientHeight || 420);

  const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance", alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(width, height);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(bgHex);

  const camera = new THREE.PerspectiveCamera(fov, width / height, 0.05, 80);
  camera.position.set(camPos[0], camPos[1], camPos[2]);
  camera.lookAt(0, 0, 0);

  // 明亮蓝白工业工作室光照
  const hemi = new THREE.HemisphereLight(0xffffff, 0xcbd5e1, 1.05);
  scene.add(hemi);

  const keyLight = new THREE.DirectionalLight(0xffffff, 1.15);
  keyLight.position.set(4.5, 7.0, 5.0);
  scene.add(keyLight);

  const rimLight = new THREE.DirectionalLight(0x93c5fd, 0.55);
  rimLight.position.set(-4.0, 3.0, -4.5);
  scene.add(rimLight);

  return { renderer, scene, camera };
}

/**
 * 工程伪彩映射：低能量为钴蓝/青绿，接近阈值转为琥珀，突破阈值呈正红。
 * 保证与 2D HUD 与手册图色系完全一致。
 */
export function evalEnergyColor(val, threshold = 0.45) {
  const v = Math.max(0, Math.min(1, Number(val) || 0));
  const t = Math.max(0.15, Math.min(0.85, Number(threshold) || 0.45));
  if (v < t * 0.55) {
    const k = v / Math.max(1e-4, t * 0.55);
    return [0.14 + 0.04 * k, 0.35 + 0.30 * k, 0.88 - 0.10 * k];
  }
  if (v < t) {
    const k = (v - t * 0.55) / Math.max(1e-4, t * 0.45);
    return [0.18 + 0.77 * k, 0.65 - 0.04 * k, 0.78 - 0.68 * k];
  }
  const k = Math.min(1, (v - t) / Math.max(1e-4, 1 - t));
  return [0.95 - 0.08 * k, 0.61 - 0.50 * k, 0.10 + 0.05 * k];
}

/**
 * 轻量 Orbit 指针交互控制器（拖拽旋转、滚轮缩放、阻尼平滑，无外部 controls 依赖差异风险）。
 */
export function attachOrbitDrag(domElement, camera, target = new THREE.Vector3(0, 0, 0), opts = {}) {
  const spherical = new THREE.Spherical().setFromVector3(camera.position.clone().sub(target));
  const minDist = opts.minDist ?? 1.8;
  const maxDist = opts.maxDist ?? 14.0;
  let dragging = false;
  let prevX = 0;
  let prevY = 0;
  let autoSpin = Boolean(opts.autoSpin);

  const onDown = (e) => {
    dragging = true;
    prevX = e.clientX;
    prevY = e.clientY;
  };
  const onMove = (e) => {
    if (!dragging) return;
    const dx = e.clientX - prevX;
    const dy = e.clientY - prevY;
    prevX = e.clientX;
    prevY = e.clientY;
    spherical.theta -= dx * 0.008;
    spherical.phi = Math.max(0.18, Math.min(Math.PI * 0.48, spherical.phi - dy * 0.008));
  };
  const onUp = () => {
    dragging = false;
  };
  const onWheel = (e) => {
    e.preventDefault();
    spherical.radius = Math.max(minDist, Math.min(maxDist, spherical.radius * (1 + Math.sign(e.deltaY) * 0.09)));
  };

  domElement.addEventListener("pointerdown", onDown);
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
  domElement.addEventListener("wheel", onWheel, { passive: false });

  return {
    setAutoSpin(v) {
      autoSpin = Boolean(v);
    },
    reset(posArr = [0, 3.2, 4.4], targetArr = [0, 0, 0]) {
      target.set(targetArr[0], targetArr[1], targetArr[2]);
      const v = new THREE.Vector3(posArr[0], posArr[1], posArr[2]).sub(target);
      spherical.setFromVector3(v);
    },
    update(dt = 0.016) {
      if (autoSpin && !dragging) {
        spherical.theta += dt * 0.35;
      }
      camera.position.copy(target).add(new THREE.Vector3().setFromSpherical(spherical));
      camera.lookAt(target);
    },
    detach() {
      domElement.removeEventListener("pointerdown", onDown);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      domElement.removeEventListener("wheel", onWheel);
    },
  };
}

/**
 * 解码板端传回的 uint8 Base64 28x28 / 14x14 热图字节流至 Float32Array [0, 1]。
 */
export function decodeHeatmapB64(b64) {
  if (!b64) return null;
  try {
    const bin = atob(b64);
    const out = new Float32Array(bin.length);
    for (let i = 0; i < bin.length; i++) {
      out[i] = bin.charCodeAt(i) / 255.0;
    }
    return out;
  } catch {
    return null;
  }
}

/**
 * 严格释放 Three.js 场景与显存资源，防页面 Tab 切换时 WebGL 上下文泄露。
 */
export function disposeThreeStage(renderer, scene, domContainer) {
  if (scene) {
    scene.traverse((obj) => {
      if (obj.geometry) obj.geometry.dispose();
      if (obj.material) {
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const m of mats) {
          if (m.map) m.map.dispose();
          m.dispose();
        }
      }
    });
  }
  if (renderer) {
    renderer.dispose();
    if (renderer.domElement && domContainer && renderer.domElement.parentNode === domContainer) {
      domContainer.removeChild(renderer.domElement);
    }
  }
}
