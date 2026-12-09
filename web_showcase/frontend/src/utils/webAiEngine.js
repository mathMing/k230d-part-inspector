/**
 * 浏览器端真实神经网络推理引擎 (onnxruntime-web Single-Thread WASM)
 * 加载同源 INT8/FP32 等价训练原型 part_cls_tritask.onnx (2.12 MB)
 * 输出:
 *   - 二分类判别 logits [1, 2] -> OK / NG 概率
 *   - 5 细类缺陷分类 [1, 5] -> ["good", "bent", "color", "flip", "scratch"]
 *   - 28x28 空间异常热图 anomaly_map [1, 1, 28, 28] -> Sigmoid 后直接驱动 2D 橙色定位框与 3D 地形高度场
 */

const SUBTYPES = ["good", "bent", "color", "flip", "scratch"];

let ortModulePromise = null;
let sessionPromise = null;
let cropCanvas = null;
let cropCtx = null;
let inputBuf = null;

function ensureCropCanvas() {
  if (!cropCanvas) {
    cropCanvas = document.createElement("canvas");
    cropCanvas.width = 224;
    cropCanvas.height = 224;
    cropCtx = cropCanvas.getContext("2d", { willReadFrequently: true });
    inputBuf = new Float32Array(3 * 224 * 224);
  }
  return { cropCtx, inputBuf };
}

async function getOrt() {
  if (!ortModulePromise) {
    ortModulePromise = import("onnxruntime-web/wasm").then((mod) => {
      const ort = mod.default || mod;
      // 强制单线程 WASM + 本地 /ort/ 路径，规避静态 HTTP 服务无 COOP/COEP 头导致的 SharedArrayBuffer 报错
      ort.env.wasm.wasmPaths = "/ort/";
      ort.env.wasm.numThreads = 1;
      ort.env.wasm.simd = true;
      return ort;
    });
  }
  return ortModulePromise;
}

export async function getTriTaskSession() {
  if (!sessionPromise) {
    sessionPromise = (async () => {
      const ort = await getOrt();
      return ort.InferenceSession.create("/models/part_cls_tritask.onnx", {
        executionProviders: ["wasm"],
      });
    })().catch((err) => {
      sessionPromise = null;
      throw err;
    });
  }
  return sessionPromise;
}

function sigmoid(x) {
  const c = Math.max(-20, Math.min(20, x));
  return 1.0 / (1.0 + Math.exp(-c));
}

function extractHeatBoxes28(prob28, rect, thresh = 0.45) {
  const gh = 28;
  const gw = 28;
  const visited = new Uint8Array(gh * gw);
  const boxes = [];
  let maxScore = 0;

  for (let i = 0; i < gh * gw; i++) {
    if (prob28[i] > maxScore) maxScore = prob28[i];
  }

  for (let r = 0; r < gh; r++) {
    for (let c = 0; c < gw; c++) {
      const start = r * gw + c;
      if (visited[start] || prob28[start] < thresh) continue;
      const stack = [start];
      visited[start] = 1;
      let r0 = r, r1 = r, c0 = c, c1 = c;
      while (stack.length) {
        const cur = stack.pop();
        const cr = Math.floor(cur / gw);
        const cc = cur % gw;
        if (cr < r0) r0 = cr;
        if (cr > r1) r1 = cr;
        if (cc < c0) c0 = cc;
        if (cc > c1) c1 = cc;
        for (const [dr, dc] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
          const nr = cr + dr;
          const nc = cc + dc;
          if (nr >= 0 && nr < gh && nc >= 0 && nc < gw) {
            const ni = nr * gw + nc;
            if (!visited[ni] && prob28[ni] >= thresh) {
              visited[ni] = 1;
              stack.push(ni);
            }
          }
        }
      }
      const bx = Math.round(rect.x + (c0 / gw) * rect.w);
      const by = Math.round(rect.y + (r0 / gh) * rect.h);
      const bw = Math.max(24, Math.round(((c1 - c0 + 1) / gw) * rect.w));
      const bh = Math.max(24, Math.round(((r1 - r0 + 1) / gh) * rect.h));
      boxes.push([bx, by, bw, bh]);
      if (boxes.length >= 4) break;
    }
    if (boxes.length >= 4) break;
  }

  return { boxes, maxScore };
}

/**
 * 将 28x28 神经网络概率矩阵上采样叠加至 Surface3DViewer 所用的 viz3d 结构。
 */
export function mergeHeatmapIntoViz3d(baseViz3d, prob28, aiMeta = null) {
  if (!prob28 || prob28.length !== 784) return baseViz3d;
  const gw = baseViz3d?.gw || 64;
  const gh = baseViz3d?.gh || 48;
  const energyGrid = new Array(gw * gh);
  const grayGrid = baseViz3d?.grayGrid ? [...baseViz3d.grayGrid] : new Array(gw * gh).fill(0.5);
  const partMaskGrid = baseViz3d?.partMaskGrid ? [...baseViz3d.partMaskGrid] : new Array(gw * gh).fill(1);
  let maxEnergy = 0;

  for (let y = 0; y < gh; y++) {
    const fy = (y / Math.max(1, gh - 1)) * 27;
    const y0 = Math.floor(fy);
    const y1 = Math.min(27, y0 + 1);
    const ty = fy - y0;
    for (let x = 0; x < gw; x++) {
      const fx = (x / Math.max(1, gw - 1)) * 27;
      const x0 = Math.floor(fx);
      const x1 = Math.min(27, x0 + 1);
      const tx = fx - x0;

      const v00 = prob28[y0 * 28 + x0];
      const v01 = prob28[y0 * 28 + x1];
      const v10 = prob28[y1 * 28 + x0];
      const v11 = prob28[y1 * 28 + x1];
      const v =
        (v00 * (1 - tx) + v01 * tx) * (1 - ty) +
        (v10 * (1 - tx) + v11 * tx) * ty;

      const idx = y * gw + x;
      const clamped = Math.max(0, Math.min(1, Number(v.toFixed(4))));
      energyGrid[idx] = clamped;
      if (clamped > maxEnergy) maxEnergy = clamped;
    }
  }

  return {
    gw,
    gh,
    grayGrid,
    energyGrid,
    partMaskGrid,
    tplMaskGrid: baseViz3d?.tplMaskGrid || null,
    missingMaskGrid: baseViz3d?.missingMaskGrid || null,
    maxEnergy: Number(maxEnergy.toFixed(3)),
    source: "onnx_wasm_tritask",
    predLabel: aiMeta?.aiLabel || "",
    predSubtype: aiMeta?.aiSubtype || "",
    predConf: aiMeta?.aiConf ?? null,
  };
}

export async function runWebTriTaskInference(
  imgSource,
  cropRect,
  displayRect = null,
  ngThresh = 0.55,
  mapThresh = 0.45
) {
  const t0 = performance.now();
  const ort = await getOrt();
  const session = await getTriTaskSession();
  const { cropCtx: ctx224, inputBuf: buf } = ensureCropCanvas();
  const mapRect = displayRect || cropRect;

  ctx224.drawImage(
    imgSource,
    cropRect.x, cropRect.y, cropRect.w, cropRect.h,
    0, 0, 224, 224
  );
  const rgba = ctx224.getImageData(0, 0, 224, 224).data;
  const plane = 224 * 224;
  for (let i = 0; i < plane; i++) {
    const p = i * 4;
    buf[i] = rgba[p] / 255.0;
    buf[plane + i] = rgba[p + 1] / 255.0;
    buf[2 * plane + i] = rgba[p + 2] / 255.0;
  }

  const inputName = session.inputNames?.[0] || "input";
  const tensor = new ort.Tensor("float32", buf, [1, 3, 224, 224]);
  const outputs = await session.run({ [inputName]: tensor });

  let tBin = null;
  let tSub = null;
  let tMap = null;
  for (const name of Object.keys(outputs)) {
    const t = outputs[name];
    if (t.data.length === 2 && !tBin) tBin = t.data;
    else if (t.data.length === 5 && !tSub) tSub = t.data;
    else if (t.data.length === 784 && !tMap) tMap = t.data;
  }
  const names = Object.keys(outputs);
  if (!tBin && names[0]) tBin = outputs[names[0]].data;
  if (!tSub && names[1]) tSub = outputs[names[1]].data;
  if (!tMap && names[2]) tMap = outputs[names[2]].data;

  // Softmax binary logits
  let ngProb = 0;
  if (tBin && tBin.length >= 2) {
    const m = Math.max(tBin[0], tBin[1]);
    const e0 = Math.exp(tBin[0] - m);
    const e1 = Math.exp(tBin[1] - m);
    ngProb = e1 / Math.max(1e-6, e0 + e1);
  }
  const aiOk = ngProb < ngThresh;
  const aiLabel = aiOk ? "AI_PASS" : "AI_NG";
  const aiConf = aiOk ? 1.0 - ngProb : ngProb;

  // 5-subtype classification
  let bestIdx = 0;
  let bestVal = -Infinity;
  if (tSub) {
    for (let i = 0; i < tSub.length; i++) {
      if (tSub[i] > bestVal) {
        bestVal = tSub[i];
        bestIdx = i;
      }
    }
  }
  const aiSubtype = SUBTYPES[bestIdx] || `sub_${bestIdx}`;

  // 28x28 anomaly heatmap
  const prob28 = new Float32Array(784);
  if (tMap && tMap.length >= 784) {
    for (let i = 0; i < 784; i++) {
      prob28[i] = sigmoid(tMap[i]);
    }
  }
  const { boxes, maxScore } = extractHeatBoxes28(prob28, mapRect, mapThresh);

  return {
    ok: true,
    aiOk,
    aiLabel,
    aiSubtype,
    aiConf: Number(aiConf.toFixed(4)),
    ngProb: Number(ngProb.toFixed(4)),
    anomalyScore: Number(maxScore.toFixed(4)),
    prob28,
    heatBoxes: boxes,
    cropRect: { ...mapRect },
    inferMs: Number((performance.now() - t0).toFixed(1)),
  };
}
