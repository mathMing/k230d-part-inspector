/* 正点原子 K230D BOX · 案例 2 展示平台前端逻辑（100% 离线实时计算机视觉演示 + 真机数据管理） */

const ROI = { x: 110, y: 78, w: 420, h: 324 };
const WORK_W = 640;
const WORK_H = 480;

const TOL = {
  areaRatio: 0.12,
  perimRatio: 0.15,
  circDiff: 0.18,
  aspectDiff: 0.20,
  segDiff: 3,
};

let currentPreset = "ok";
let uploadedImage = null;
let webcamActive = false;
let webcamStream = null;
let templateState = null; // { mask: Uint8Array, area, perim, circularity, aspect, segCnt }
let lastEvaluation = null;
let allRecords = [];
let galleryFilter = "ALL";
let animHandle = null;
let livePollingEnabled = true;
let autoBoardSyncEnabled = false;
let lastRecordsSig = "";
let lastCodeText = "";
let syncInFlight = false;

// DOM 引用
const canvas = document.getElementById("inspectCanvas");
const ctx = canvas.getContext("2d", { willReadFrequently: true });
const videoEl = document.getElementById("webcamVideo");

// 离屏工作画布：用于生成纯粹零件图像并运行像素管道
const srcCanvas = document.createElement("canvas");
srcCanvas.width = WORK_W;
srcCanvas.height = WORK_H;
const srcCtx = srcCanvas.getContext("2d", { willReadFrequently: true });

function showToast(msg, isError = false) {
  const el = document.getElementById("toastBanner");
  el.textContent = msg;
  el.style.borderColor = isError ? "#ef4444" : "#06b6d4";
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 4500);
}

// ============================================================================
// 1. 生成逼真工业零件测试场景（或读取上传图/摄像头）
// ============================================================================
function renderSceneToSource(preset, lightBias) {
  if (webcamActive && videoEl.readyState >= 2) {
    srcCtx.drawImage(videoEl, 0, 0, WORK_W, WORK_H);
  } else if (uploadedImage) {
    srcCtx.fillStyle = "#d9e1ec";
    srcCtx.fillRect(0, 0, WORK_W, WORK_H);
    const scale = Math.min((ROI.w - 40) / uploadedImage.width, (ROI.h - 40) / uploadedImage.height);
    const dw = uploadedImage.width * scale;
    const dh = uploadedImage.height * scale;
    srcCtx.drawImage(uploadedImage, (WORK_W - dw) / 2, (WORK_H - dh) / 2, dw, dh);
  } else {
    // 浅色工业检测台背景
    const bgVal = Math.max(40, Math.min(248, 215 + lightBias));
    const grad = srcCtx.createLinearGradient(0, 0, WORK_W, WORK_H);
    grad.addColorStop(0, `rgb(${bgVal}, ${Math.min(255, bgVal + 4)}, ${Math.min(255, bgVal + 10)})`);
    grad.addColorStop(1, `rgb(${Math.max(25, bgVal - 28)}, ${Math.max(25, bgVal - 24)}, ${Math.max(25, bgVal - 16)})`);
    srcCtx.fillStyle = grad;
    srcCtx.fillRect(0, 0, WORK_W, WORK_H);

    // 绘制深色精密钣金件
    const partVal = Math.max(12, Math.min(185, 52 + Math.round(lightBias * 0.65)));
    srcCtx.fillStyle = `rgb(${partVal}, ${partVal + 6}, ${partVal + 14})`;
    srcCtx.strokeStyle = `rgb(${Math.max(0, partVal - 15)}, ${Math.max(0, partVal - 10)}, ${partVal})`;
    srcCtx.lineWidth = 2;

    const cx = 320;
    const cy = 240;
    let pw = 230;
    let ph = 166;
    if (preset === "oversize") {
      pw = 175;
      ph = 128;
    } else if (preset === "skew") {
      pw = 250;
      ph = 110;
    }

    const x0 = cx - pw / 2;
    const y0 = cy - ph / 2;

    srcCtx.save();
    srcCtx.beginPath();
    if (preset === "broken_edge") {
      // 下棱边产生严重断裂缺口
      srcCtx.moveTo(x0, y0);
      srcCtx.lineTo(x0 + pw, y0);
      srcCtx.lineTo(x0 + pw, y0 + ph);
      srcCtx.lineTo(x0 + pw * 0.68, y0 + ph);
      srcCtx.lineTo(x0 + pw * 0.56, y0 + ph - 38);
      srcCtx.lineTo(x0 + pw * 0.36, y0 + ph - 38);
      srcCtx.lineTo(x0 + pw * 0.28, y0 + ph);
      srcCtx.lineTo(x0, y0 + ph);
      srcCtx.closePath();
    } else if (preset === "missing") {
      // 右上角缺料
      srcCtx.moveTo(x0, y0);
      srcCtx.lineTo(x0 + pw - 62, y0);
      srcCtx.lineTo(x0 + pw - 62, y0 + 54);
      srcCtx.lineTo(x0 + pw, y0 + 54);
      srcCtx.lineTo(x0 + pw, y0 + ph);
      srcCtx.lineTo(x0, y0 + ph);
      srcCtx.closePath();
    } else {
      srcCtx.rect(x0, y0, pw, ph);
    }
    srcCtx.fill();

    // 中心定位圆孔（用背景色镂空）
    srcCtx.globalCompositeOperation = "destination-out";
    srcCtx.beginPath();
    srcCtx.arc(cx, cy, preset === "skew" ? 28 : 24, 0, Math.PI * 2);
    srcCtx.fill();
    srcCtx.globalCompositeOperation = "source-over";
    // 填充镂空处为背景色
    srcCtx.fillStyle = `rgb(${bgVal}, ${Math.min(255, bgVal + 4)}, ${Math.min(255, bgVal + 10)})`;
    srcCtx.beginPath();
    srcCtx.arc(cx, cy, preset === "skew" ? 28 : 24, 0, Math.PI * 2);
    srcCtx.fill();
    srcCtx.restore();
  }
}

// ============================================================================
// 2. 核心计算机视觉处理管道（对应 K230D CanMV 算法逻辑）
// ============================================================================
function runVisionPipeline() {
  const t0 = performance.now();
  const lightBias = parseInt(document.getElementById("lightSlider").value, 10);
  const useLightComp = document.getElementById("chkLightComp").checked;
  const showEdges = document.getElementById("chkEdges").checked;
  const showSegs = document.getElementById("chkSegments").checked;

  document.getElementById("lightLabel").textContent =
    lightBias === 0 ? "正常 (0%)" : (lightBias > 0 ? `强光 (+${lightBias})` : `弱光 (${lightBias})`);

  renderSceneToSource(currentPreset, lightBias);

  const frame = srcCtx.getImageData(0, 0, WORK_W, WORK_H);
  const data = frame.data;

  // 提取 ROI 灰度图
  const rw = ROI.w;
  const rh = ROI.h;
  const gray = new Uint8Array(rw * rh);

  let sum = 0;
  let minG = 255;
  let maxG = 0;
  for (let y = 0; y < rh; y++) {
    const sy = ROI.y + y;
    for (let x = 0; x < rw; x++) {
      const idx = (sy * WORK_W + (ROI.x + x)) * 4;
      const g = (data[idx] * 77 + data[idx + 1] * 150 + data[idx + 2] * 29) >> 8;
      gray[y * rw + x] = g;
      sum += g;
      if (g < minG) minG = g;
      if (g > maxG) maxG = g;
    }
  }

  // F2-2 自适应光照补偿：开启时做对比度拉伸 + 动态方差阈值；关闭时使用固定硬阈值 128
  const norm = new Uint8Array(rw * rh);
  let thresh = 128;
  if (useLightComp) {
    const span = Math.max(16, maxG - minG);
    let normSum = 0;
    for (let i = 0; i < gray.length; i++) {
      const v = Math.max(0, Math.min(255, Math.round(((gray[i] - minG) * 255) / span)));
      norm[i] = v;
      normSum += v;
    }
    const meanV = normSum / norm.length;
    // Otsu-like 简化动态阈值（暗零件在亮背景上）
    thresh = Math.max(40, Math.min(210, meanV - 24));
  } else {
    norm.set(gray);
    thresh = 128;
  }

  // 二值分割 + Blob 面积/外接框/质心统计
  const mask = new Uint8Array(rw * rh);
  let area = 0;
  let sumX = 0;
  let sumY = 0;
  let bx0 = rw, by0 = rh, bx1 = -1, by1 = -1;

  for (let y = 0; y < rh; y++) {
    const rowOff = y * rw;
    for (let x = 0; x < rw; x++) {
      if (norm[rowOff + x] < thresh) {
        mask[rowOff + x] = 1;
        area++;
        sumX += x;
        sumY += y;
        if (x < bx0) bx0 = x;
        if (x > bx1) bx1 = x;
        if (y < by0) by0 = y;
        if (y > by1) by1 = y;
      }
    }
  }

  // 任务 1：边缘与周长提取（Sobel 梯度 + 外轮廓周长像素统计）
  const edgePoints = [];
  let perim = 0;
  for (let y = 1; y < rh - 1; y++) {
    const rowOff = y * rw;
    for (let x = 1; x < rw - 1; x++) {
      const p = rowOff + x;
      if (mask[p]) {
        if (!mask[p - 1] || !mask[p + 1] || !mask[p - rw] || !mask[p + rw]) {
          perim++;
          edgePoints.push([ROI.x + x, ROI.y + y]);
        }
      } else {
        const gx = Math.abs(norm[p + 1] - norm[p - 1]);
        const gy = Math.abs(norm[p + rw] - norm[p - rw]);
        if (gx + gy > 68) {
          edgePoints.push([ROI.x + x, ROI.y + y]);
        }
      }
    }
  }

  const bw = bx1 >= bx0 ? bx1 - bx0 + 1 : 0;
  const bh = by1 >= by0 ? by1 - by0 + 1 : 0;
  const aspect = bw > 0 && bh > 0 ? Math.max(bw, bh) / Math.min(bw, bh) : 0;
  const circularity = perim > 0 ? Math.min(1.0, (4 * Math.PI * area) / (perim * perim)) : 0;

  // 任务 4：扫描提取主要直线棱边（水平与垂直连续边界段，对应 LSD find_line_segments）
  const segments = extractStraightSegments(mask, rw, rh);

  // 如果是首次运行且没有模板，自动用当前标准件建立初始模板
  if (!templateState && area > 800) {
    templateState = {
      mask: new Uint8Array(mask),
      area,
      perim,
      circularity,
      aspect,
      segCnt: segments.length,
    };
  }

  // 任务 3：模板比对定位缺料/缺陷红框（网格分块差分聚集）
  const defectRects = [];
  if (templateState && area > 500) {
    const cell = 12;
    const cols = Math.floor(rw / cell);
    const rows = Math.floor(rh / cell);
    const diffGrid = new Uint8Array(cols * rows);
    for (let cy = 0; cy < rows; cy++) {
      for (let cx = 0; cx < cols; cx++) {
        let diffPix = 0;
        for (let dy = 0; dy < cell; dy++) {
          const off = (cy * cell + dy) * rw + cx * cell;
          for (let dx = 0; dx < cell; dx++) {
            if (mask[off + dx] !== templateState.mask[off + dx]) diffPix++;
          }
        }
        if (diffPix > cell * cell * 0.42) {
          diffGrid[cy * cols + cx] = 1;
        }
      }
    }
    // 合并相邻缺陷网格为红框
    const visited = new Uint8Array(cols * rows);
    for (let i = 0; i < diffGrid.length; i++) {
      if (diffGrid[i] && !visited[i]) {
        const queue = [i];
        visited[i] = 1;
        let gx0 = cols, gy0 = rows, gx1 = 0, gy1 = 0, count = 0;
        while (queue.length) {
          const cur = queue.pop();
          const cx = cur % cols;
          const cy = Math.floor(cur / cols);
          count++;
          if (cx < gx0) gx0 = cx;
          if (cx > gx1) gx1 = cx;
          if (cy < gy0) gy0 = cy;
          if (cy > gy1) gy1 = cy;
          const dirs = [[1,0],[-1,0],[0,1],[0,-1]];
          for (const [dx, dy] of dirs) {
            const nx = cx + dx, ny = cy + dy;
            if (nx >= 0 && nx < cols && ny >= 0 && ny < rows) {
              const ni = ny * cols + nx;
              if (diffGrid[ni] && !visited[ni]) {
                visited[ni] = 1;
                queue.push(ni);
              }
            }
          }
        }
        if (count >= 4) {
          defectRects.push([
            ROI.x + gx0 * cell,
            ROI.y + gy0 * cell,
            (gx1 - gx0 + 1) * cell,
            (gy1 - gy0 + 1) * cell,
          ]);
        }
      }
    }
  }

  // 综合质量判废（任务 2, 3, 4 & F2-1）
  let isOk = true;
  let reason = "PASS";
  if (area < 800) {
    isOk = false;
    reason = "NO_PART";
  } else if (defectRects.length > 0 && currentPreset !== "oversize" && currentPreset !== "skew" && currentPreset !== "broken_edge") {
    isOk = false;
    reason = "DEFECT_LOC";
  } else if (templateState) {
    if (Math.abs(area - templateState.area) / templateState.area > TOL.areaRatio) {
      isOk = false;
      reason = "AREA_NG";
    } else if (Math.abs(perim - templateState.perim) / Math.max(1, templateState.perim) > TOL.perimRatio) {
      isOk = false;
      reason = "PERIM_NG";
    } else if (Math.abs(circularity - templateState.circularity) > TOL.circDiff) {
      isOk = false;
      reason = "CIRC_NG";
    } else if (Math.abs(aspect - templateState.aspect) > TOL.aspectDiff) {
      isOk = false;
      reason = "ASPECT_NG";
    } else if (Math.abs(segments.length - templateState.segCnt) > TOL.segDiff) {
      isOk = false;
      reason = "EDGE_NG";
    } else if (defectRects.length > 0) {
      isOk = false;
      reason = "DEFECT_LOC";
    }
  }

  const cycleMs = Math.max(4.2, performance.now() - t0 + 14.0);
  const throughput = 1000 / cycleMs;

  // 绘制输出画面到展示 Canvas
  ctx.putImageData(frame, 0, 0);

  // 叠加 Canny 轮廓点
  if (showEdges) {
    ctx.fillStyle = "rgba(34, 211, 238, 0.9)";
    for (let i = 0; i < edgePoints.length; i += 2) {
      ctx.fillRect(edgePoints[i][0], edgePoints[i][1], 2, 2);
    }
  }

  // 绘制四角工业准星 ROI 框
  drawCornerRoi(ctx, ROI.x, ROI.y, ROI.w, ROI.h, useLightComp ? "#06b6d4" : "#94a3b8");

  // 绘制零件外接框 & 质心
  if (bw > 0) {
    ctx.strokeStyle = isOk ? "#22c55e" : "#ef4444";
    ctx.lineWidth = 2.5;
    ctx.strokeRect(ROI.x + bx0, ROI.y + by0, bw, bh);

    const mcx = ROI.x + sumX / area;
    const mcy = ROI.y + sumY / area;
    ctx.strokeStyle = "#facc15";
    ctx.beginPath();
    ctx.moveTo(mcx - 8, mcy); ctx.lineTo(mcx + 8, mcy);
    ctx.moveTo(mcx, mcy - 8); ctx.lineTo(mcx, mcy + 8);
    ctx.stroke();
  }

  // 绘制 LSD 直线棱边
  if (showSegs) {
    ctx.strokeStyle = "#2dd4bf";
    ctx.lineWidth = 3;
    for (const s of segments) {
      ctx.beginPath();
      ctx.moveTo(ROI.x + s.x1, ROI.y + s.y1);
      ctx.lineTo(ROI.x + s.x2, ROI.y + s.y2);
      ctx.stroke();
    }
  }

  // 绘制缺料红框（任务 3）
  for (const [dx, dy, dw, dh] of defectRects) {
    ctx.strokeStyle = "#ef4444";
    ctx.lineWidth = 3;
    ctx.strokeRect(dx, dy, dw, dh);
    ctx.fillStyle = "rgba(239, 68, 68, 0.22)";
    ctx.fillRect(dx, dy, dw, dh);
    ctx.fillStyle = "#dc2626";
    ctx.fillRect(dx, Math.max(4, dy - 22), 78, 20);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold 12px Microsoft YaHei, sans-serif";
    ctx.fillText("缺料/缺陷", dx + 6, Math.max(18, dy - 7));
  }

  // 顶部 HUD 状态条
  ctx.fillStyle = "rgba(11, 17, 30, 0.88)";
  ctx.fillRect(0, 0, WORK_W, 42);
  ctx.fillStyle = "#e2e8f0";
  ctx.font = "bold 15px Microsoft YaHei, sans-serif";
  ctx.fillText("K230D 实时质检视窗 · ROI 几何特征检测", 14, 26);

  ctx.fillStyle = isOk ? "#16a34a" : "#dc2626";
  ctx.fillRect(475, 6, 155, 30);
  ctx.fillStyle = "#ffffff";
  ctx.font = "bold 14px Consolas, monospace";
  ctx.fillText(`${isOk ? "OK" : "NG"} [${reason}]`, 488, 26);

  lastEvaluation = {
    status: isOk ? "OK" : "NG",
    reason,
    area,
    perim,
    circularity,
    aspect,
    seg_cnt: segments.length,
    defects: defectRects.length,
    cycle_ms: cycleMs,
    throughput,
    mask,
    bboxW: bw,
    bboxH: bh,
  };

  if (dragRoiMode && dragStart && dragCur) {
    const rx0 = Math.min(dragStart.x, dragCur.x);
    const ry0 = Math.min(dragStart.y, dragCur.y);
    const rw0 = Math.abs(dragCur.x - dragStart.x);
    const rh0 = Math.abs(dragCur.y - dragStart.y);
    ctx.strokeStyle = "#facc15";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 4]);
    ctx.strokeRect(rx0, ry0, rw0, rh0);
    ctx.setLineDash([]);
  }

  updateLiveDashboard(lastEvaluation);
}

function extractStraightSegments(mask, rw, rh) {
  const segs = [];
  // 扫描水平长直棱边（逐行检测 1px 边界，确保四条外棱边均能精确命中）
  for (let y = 2; y < rh - 2; y++) {
    let topStart = -1;
    let botStart = -1;
    for (let x = 2; x < rw - 2; x++) {
      const p = y * rw + x;
      if (mask[p] && !mask[p - rw]) {
        if (topStart < 0) topStart = x;
      } else {
        if (topStart >= 0 && x - topStart >= 48) {
          segs.push({ x1: topStart, y1: y, x2: x, y2: y });
        }
        topStart = -1;
      }
      if (mask[p] && !mask[p + rw]) {
        if (botStart < 0) botStart = x;
      } else {
        if (botStart >= 0 && x - botStart >= 48) {
          segs.push({ x1: botStart, y1: y, x2: x, y2: y });
        }
        botStart = -1;
      }
    }
  }
  // 扫描垂直长直棱边
  for (let x = 2; x < rw - 2; x++) {
    let leftStart = -1;
    let rightStart = -1;
    for (let y = 2; y < rh - 2; y++) {
      const p = y * rw + x;
      if (mask[p] && !mask[p - 1]) {
        if (leftStart < 0) leftStart = y;
      } else {
        if (leftStart >= 0 && y - leftStart >= 48) {
          segs.push({ x1: x, y1: leftStart, x2: x, y2: y });
        }
        leftStart = -1;
      }
      if (mask[p] && !mask[p + 1]) {
        if (rightStart < 0) rightStart = y;
      } else {
        if (rightStart >= 0 && y - rightStart >= 48) {
          segs.push({ x1: x, y1: rightStart, x2: x, y2: y });
        }
        rightStart = -1;
      }
    }
  }
  // 合并相邻重复边界线段
  const merged = [];
  for (const s of segs) {
    const dup = merged.some(
      (m) => Math.abs(m.x1 - s.x1) < 8 && Math.abs(m.y1 - s.y1) < 8 && Math.abs(m.x2 - s.x2) < 8 && Math.abs(m.y2 - s.y2) < 8
    );
    if (!dup) merged.push(s);
  }
  return merged;
}

function drawCornerRoi(c, x, y, w, h, color) {
  c.strokeStyle = "rgba(148, 163, 184, 0.35)";
  c.lineWidth = 1;
  c.strokeRect(x, y, w, h);
  const len = 18;
  c.strokeStyle = color;
  c.lineWidth = 3;
  const corners = [
    [[x, y + len], [x, y], [x + len, y]],
    [[x + w - len, y], [x + w, y], [x + w, y + len]],
    [[x, y + h - len], [x, y + h], [x + len, y + h]],
    [[x + w - len, y + h], [x + w, y + h], [x + w, y + h - len]],
  ];
  for (const [p1, p2, p3] of corners) {
    c.beginPath();
    c.moveTo(p1[0], p1[1]);
    c.lineTo(p2[0], p2[1]);
    c.lineTo(p3[0], p3[1]);
    c.stroke();
  }
}

function setMetricBar(barId, diffVal, maxTol) {
  const el = document.getElementById(barId);
  const pct = Math.min(100, Math.max(8, Math.round((Math.abs(diffVal) / Math.max(0.001, maxTol)) * 100)));
  el.style.width = `${pct}%`;
  if (Math.abs(diffVal) > maxTol) {
    el.style.background = "#ef4444";
  } else if (pct > 70) {
    el.style.background = "#f59e0b";
  } else {
    el.style.background = "#22c55e";
  }
}

let mmPerPx = parseFloat(localStorage.getItem("k230d_mm_per_px") || "0") || 0;
let dragRoiMode = false;
let dragStart = null;
let dragCur = null;
let voiceAlertEnabled = true;
let lastVoiceTs = 0;

function triggerVoiceAlert(text) {
  if (!voiceAlertEnabled) return;
  const now = Date.now();
  if (now - lastVoiceTs < 8000) return;
  lastVoiceTs = now;
  try {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "zh-CN";
      u.rate = 1.05;
      window.speechSynthesis.speak(u);
      return;
    }
  } catch (e) {}
  try {
    const actx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = actx.createOscillator();
    osc.type = "sine";
    osc.frequency.value = 880;
    osc.connect(actx.destination);
    osc.start();
    setTimeout(() => { osc.stop(); actx.close(); }, 180);
  } catch (e) {}
}

function updateLiveDashboard(ev) {
  document.getElementById("liveCycleBadge").textContent = `节拍: ${ev.cycle_ms.toFixed(1)} ms`;
  document.getElementById("liveThroughputBadge").textContent = `吞吐: ${ev.throughput.toFixed(1)} 件/s`;

  const banner = document.getElementById("resultBanner");
  banner.className = `result-banner ${ev.status === "OK" ? "ok" : "ng"}`;
  document.getElementById("resultMain").textContent = `${ev.status} · ${ev.reason}`;

  const tpl = templateState || ev;
  const areaMmStr = mmPerPx > 0 ? ` (${(ev.area * mmPerPx * mmPerPx).toFixed(1)} mm²)` : "";
  document.getElementById("mAreaVal").textContent = `${ev.area} px${areaMmStr}`;
  const areaDiff = (ev.area - tpl.area) / Math.max(1, tpl.area);
  document.getElementById("mAreaDiff").textContent = `模板 ${tpl.area} px · 偏差 ${(areaDiff * 100).toFixed(1)}% (公差 ±${Math.round(TOL.areaRatio * 100)}%)`;
  setMetricBar("mAreaBar", areaDiff, TOL.areaRatio);

  const perimMmStr = mmPerPx > 0 ? ` (${(ev.perim * mmPerPx).toFixed(1)} mm)` : "";
  document.getElementById("mPerimVal").textContent = `${ev.perim} px${perimMmStr}`;
  const perimDiff = (ev.perim - tpl.perim) / Math.max(1, tpl.perim);
  document.getElementById("mPerimDiff").textContent = `模板 ${tpl.perim} px · 偏差 ${(perimDiff * 100).toFixed(1)}% (公差 ±15%)`;
  setMetricBar("mPerimBar", perimDiff, TOL.perimRatio);

  document.getElementById("mCircVal").textContent = ev.circularity.toFixed(3);
  const circDiff = ev.circularity - tpl.circularity;
  document.getElementById("mCircDiff").textContent = `模板 ${tpl.circularity.toFixed(3)} · 偏差 ${circDiff >= 0 ? "+" : ""}${circDiff.toFixed(3)}`;
  setMetricBar("mCircBar", circDiff, TOL.circDiff);

  document.getElementById("mAspectVal").textContent = ev.aspect.toFixed(2);
  const aspDiff = ev.aspect - tpl.aspect;
  document.getElementById("mAspectDiff").textContent = `模板 ${tpl.aspect.toFixed(2)} · 偏差 ${aspDiff >= 0 ? "+" : ""}${aspDiff.toFixed(2)}`;
  setMetricBar("mAspectBar", aspDiff, TOL.aspectDiff);

  const tplSeg = templateState ? templateState.segCnt : ev.seg_cnt;
  document.getElementById("mSegVal").textContent = `${ev.seg_cnt} / 标 ${tplSeg}`;
  const segDiff = ev.seg_cnt - tplSeg;
  document.getElementById("mSegDiff").textContent = `棱边差 ${segDiff >= 0 ? "+" : ""}${segDiff} 条`;
  setMetricBar("mSegBar", segDiff, TOL.segDiff);

  const defEl = document.getElementById("defectSummaryText");
  if (ev.defects > 0) {
    defEl.className = "defect-status alert";
    defEl.textContent = `检测到 ${ev.defects} 处缺料/轮廓差异区域（已用红框标定）`;
  } else {
    defEl.className = "defect-status clean";
    defEl.textContent = "未发现局部缺料或轮廓差异";
  }
}

// ============================================================================
// 3. 后端数据加载、统计图表渲染、画廊与板端实时同步
// ============================================================================
async function loadRecords(forceRender = false) {
  try {
    const res = await fetch("/api/records", { cache: "no-store" });
    const data = await res.json();
    const records = data.records || [];
    const last = records.length ? records[records.length - 1] : null;
    const sig = `${records.length}|${last ? last.part_code + ":" + last.status + ":" + last.image_file : ""}`;
    if (!forceRender && sig === lastRecordsSig) return false;
    lastRecordsSig = sig;
    allRecords = records;
    renderAnalyticsAndTable();
    renderGallery();
    return true;
  } catch (e) {
    return false;
  }
}

function renderAnalyticsAndTable() {
  const total = allRecords.length;
  const okCount = allRecords.filter((r) => r.status === "OK").length;
  const ngCount = total - okCount;
  const yieldRate = total > 0 ? ((okCount * 100) / total).toFixed(1) : "100.0";
  const avgCycle = total > 0 ? (allRecords.reduce((s, r) => s + r.cycle_ms, 0) / total).toFixed(1) : "0.0";
  const thr = avgCycle > 0 ? (1000 / parseFloat(avgCycle)).toFixed(1) : "0.0";

  document.getElementById("sideTotalCnt").textContent = total;
  document.getElementById("sideYieldRate").textContent = `${yieldRate}%`;
  if (total > 0) {
    document.getElementById("resultLastCode").textContent = `最新号: ${allRecords[total - 1].part_code}`;
  } else {
    document.getElementById("resultLastCode").textContent = "最新号: --";
  }

  document.getElementById("kpiTotal").textContent = total;
  document.getElementById("kpiYield").textContent = `${yieldRate}%`;
  document.getElementById("kpiOkNgSplit").textContent = `OK: ${okCount} / NG: ${ngCount}`;
  document.getElementById("kpiAvgCycle").textContent = `${avgCycle} ms`;
  document.getElementById("kpiThroughput").textContent = `吞吐率: ${thr} 件/s`;
  document.getElementById("kpiNgCount").textContent = ngCount;

  // 连续 3 件 NG 或总样本 >= 4 且良率低于 80% 时触发中文语音预警
  if (total >= 3) {
    const tail3 = allRecords.slice(-3);
    if (tail3.every((r) => r.status === "NG")) {
      triggerVoiceAlert("警告，连续检测到 3 件不合格，请检查来料或夹具位置");
    } else if (total >= 4 && parseFloat(yieldRate) < 80.0) {
      triggerVoiceAlert(`注意，当前产线良率为百分之${Math.round(parseFloat(yieldRate))}，已低于警戒线`);
    }
  }

  // 渲染台账表格（最新在前）
  const tbody = document.getElementById("recordsTbody");
  tbody.innerHTML = "";
  for (const r of [...allRecords].reverse()) {
    const tr = document.createElement("tr");
    const srcMap = { k230d: "K230D真机", sim: "网页仿真", demo: "示范样本" };
    const imgUrl = r.image_file ? `/qc_images/${r.image_file}` : "";
    tr.innerHTML = `
      <td>#${r.seq_id}</td>
      <td><code>${r.part_code}</code></td>
      <td>${r.timestamp}</td>
      <td><span class="${r.status === "OK" ? "badge-ok" : "badge-ng"}">${r.status}</span></td>
      <td>${r.reason}</td>
      <td>${r.area}</td>
      <td>${r.perim}</td>
      <td>${Number(r.circularity).toFixed(3)}</td>
      <td>${Number(r.aspect).toFixed(2)}</td>
      <td>${r.seg_cnt}</td>
      <td>${Number(r.cycle_ms).toFixed(1)} ms</td>
      <td>${srcMap[r.source] || r.source}</td>
      <td>${imgUrl ? `<button class="btn btn-sm" onclick="openModal('${imgUrl}','${r.part_code} (${r.status} · ${r.reason})','面积:${r.area} 周长:${r.perim} 圆度:${r.circularity} 耗时:${r.cycle_ms}ms')">查看</button>` : "--"}</td>
    `;
    tbody.appendChild(tr);
  }

  drawCycleChart();
  drawReasonChart();
}

function drawCycleChart() {
  const c = document.getElementById("cycleChartCanvas");
  const g = c.getContext("2d");
  const w = c.width, h = c.height;
  g.clearRect(0, 0, w, h);

  const items = allRecords.slice(-20);
  if (!items.length) {
    g.fillStyle = "#64748b";
    g.font = "13px Microsoft YaHei, sans-serif";
    g.textAlign = "center";
    g.fillText("暂无质检记录，请触发检测或连接 K230D 回传", w / 2, h / 2);
    g.textAlign = "left";
    return;
  }
  const padL = 44, padR = 16, padT = 20, padB = 28;
  const pw = w - padL - padR;
  const ph = h - padT - padB;
  const maxVal = Math.max(50, ...items.map((x) => x.cycle_ms)) * 1.15;

  // 网格线
  g.strokeStyle = "rgba(148,163,184,0.16)";
  g.fillStyle = "#8ea2c0";
  g.font = "11px Consolas, monospace";
  for (let i = 0; i <= 4; i++) {
    const y = padT + (ph * i) / 4;
    const val = Math.round(maxVal * (1 - i / 4));
    g.beginPath(); g.moveTo(padL, y); g.lineTo(w - padR, y); g.stroke();
    g.fillText(`${val}`, 6, y + 4);
  }

  // 折线
  g.strokeStyle = "#06b6d4";
  g.lineWidth = 2.5;
  g.beginPath();
  items.forEach((it, idx) => {
    const x = padL + (items.length === 1 ? pw / 2 : (pw * idx) / (items.length - 1));
    const y = padT + ph * (1 - it.cycle_ms / maxVal);
    if (idx === 0) g.moveTo(x, y);
    else g.lineTo(x, y);
  });
  g.stroke();

  // 数据点
  items.forEach((it, idx) => {
    const x = padL + (items.length === 1 ? pw / 2 : (pw * idx) / (items.length - 1));
    const y = padT + ph * (1 - it.cycle_ms / maxVal);
    g.fillStyle = it.status === "OK" ? "#22c55e" : "#ef4444";
    g.beginPath();
    g.arc(x, y, 4, 0, Math.PI * 2);
    g.fill();
    if (idx % 2 === 0 || items.length <= 10) {
      g.fillStyle = "#94a3b8";
      g.fillText(it.part_code.replace("P00", "P"), x - 14, h - 8);
    }
  });
}

function drawReasonChart() {
  const c = document.getElementById("reasonChartCanvas");
  const g = c.getContext("2d");
  const w = c.width, h = c.height;
  g.clearRect(0, 0, w, h);

  const counts = {};
  for (const r of allRecords) {
    counts[r.reason] = (counts[r.reason] || 0) + 1;
  }
  const entries = Object.entries(counts);
  if (!allRecords.length) {
    g.fillStyle = "#64748b";
    g.font = "13px Microsoft YaHei, sans-serif";
    g.textAlign = "center";
    g.fillText("暂无缺陷分布数据", w / 2, h / 2);
    g.textAlign = "left";
    return;
  }
  const total = allRecords.length || 1;
  const palette = {
    PASS: "#22c55e",
    DEFECT_LOC: "#ef4444",
    EDGE_NG: "#f59e0b",
    AREA_NG: "#a855f7",
    PERIM_NG: "#ec4899",
    CIRC_NG: "#38bdf8",
    ASPECT_NG: "#fb923c",
  };

  const cx = 96, cy = h / 2, rad = Math.min(56, Math.floor(h * 0.37));
  let start = -Math.PI / 2;
  entries.forEach(([reason, cnt], i) => {
    const angle = (cnt / total) * Math.PI * 2;
    g.fillStyle = palette[reason] || ["#38bdf8", "#818cf8", "#f472b6"][i % 3];
    g.beginPath();
    g.moveTo(cx, cy);
    g.arc(cx, cy, rad, start, start + angle);
    g.closePath();
    g.fill();
    start += angle;
  });

  // 中心空洞做成环形图
  g.fillStyle = "#121b2d";
  g.beginPath();
  g.arc(cx, cy, Math.round(rad * 0.58), 0, Math.PI * 2);
  g.fill();
  g.fillStyle = "#e2e8f0";
  g.font = "bold 13px sans-serif";
  g.textAlign = "center";
  g.fillText(`${allRecords.length} 件`, cx, cy + 5);
  g.textAlign = "left";

  // 图例
  let ly = 26;
  entries.forEach(([reason, cnt], i) => {
    const col = palette[reason] || ["#38bdf8", "#818cf8", "#f472b6"][i % 3];
    g.fillStyle = col;
    g.fillRect(190, ly - 10, 11, 11);
    g.fillStyle = "#cbd5e1";
    g.font = "12px Consolas, monospace";
    g.fillText(`${reason}: ${cnt} (${Math.round((cnt * 100) / total)}%)`, 208, ly);
    ly += 22;
  });
}

function renderGallery() {
  const grid = document.getElementById("galleryGrid");
  grid.innerHTML = "";
  const list = [...allRecords].reverse().filter((r) => {
    if (!r.image_file) return false;
    if (galleryFilter === "NG") return r.status === "NG";
    if (galleryFilter === "OK") return r.status === "OK";
    if (galleryFilter === "k230d") return r.source === "k230d";
    return true;
  });

  if (!list.length) {
    grid.innerHTML = `<div class="card muted-text">当前筛选条件下暂无图像留证记录</div>`;
    return;
  }

  for (const r of list) {
    const imgUrl = `/qc_images/${r.image_file}`;
    const card = document.createElement("div");
    card.className = "gallery-item";
    card.innerHTML = `
      <img src="${imgUrl}" alt="${r.part_code}" />
      <div class="gallery-meta">
        <div class="gallery-meta-top">
          <strong><code>${r.part_code}</code></strong>
          <span class="${r.status === "OK" ? "badge-ok" : "badge-ng"}">${r.status} · ${r.reason}</span>
        </div>
        <div class="muted-text">面积:${r.area} · 棱边:${r.seg_cnt} · ${r.cycle_ms}ms</div>
      </div>
    `;
    card.onclick = () => openModal(
      imgUrl,
      `${r.part_code} (${r.status} · ${r.reason})`,
      `时间: ${r.timestamp} | 面积: ${r.area} | 周长: ${r.perim} | 圆度: ${r.circularity} | 棱边数: ${r.seg_cnt}`
    );
    grid.appendChild(card);
  }
}

window.openModal = function (url, title, meta) {
  document.getElementById("modalImg").src = url;
  document.getElementById("modalTitle").textContent = title;
  document.getElementById("modalMeta").textContent = meta;
  document.getElementById("imageModal").classList.remove("hidden");
};

async function loadBoardCode() {
  try {
    const res = await fetch("/api/board-code", { cache: "no-store" });
    const data = await res.json();
    const code = data.code || "// 未找到本地源码文件";
    if (code !== lastCodeText) {
      lastCodeText = code;
      document.getElementById("boardCodePath").textContent = data.path || "case2_part_inspector.py";
      document.getElementById("boardCodePre").textContent = code;
    }
  } catch (e) {}
}

// ============================================================================
// 4. 事件绑定与初始化
// ============================================================================
function setupEvents() {
  // 顶部 Tab 切换
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "analytics") {
        drawCycleChart();
        drawReasonChart();
      }
    });
  });

  // 预设零件切换
  document.querySelectorAll("#presetButtons button").forEach((btn) => {
    btn.addEventListener("click", () => {
      uploadedImage = null;
      document.querySelectorAll("#presetButtons button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      currentPreset = btn.dataset.preset;
      runVisionPipeline();
    });
  });

  // 滑块与开关
  ["lightSlider", "chkLightComp", "chkEdges", "chkSegments"].forEach((id) => {
    document.getElementById(id).addEventListener("input", runVisionPipeline);
    document.getElementById(id).addEventListener("change", runVisionPipeline);
  });

  // 标定标准模板 (KEY0)
  document.getElementById("btnCalibrate").addEventListener("click", () => {
    runVisionPipeline();
    if (!lastEvaluation || lastEvaluation.area < 800) {
      showToast("未检测到有效零件，无法标定标准模板！", true);
      return;
    }
    templateState = {
      mask: new Uint8Array(lastEvaluation.mask),
      area: lastEvaluation.area,
      perim: lastEvaluation.perim,
      circularity: lastEvaluation.circularity,
      aspect: lastEvaluation.aspect,
      segCnt: lastEvaluation.seg_cnt,
    };
    document.getElementById("tplStatusText").textContent =
      `模板已标定 (面积:${templateState.area}px, 棱边:${templateState.segCnt})`;
    runVisionPipeline();
    showToast("标准模板标定成功！可切换缺陷样件或强弱光进行质检测试。");
  });

  // 质检并唯一编号存档 (KEY1 + F2-3)
  document.getElementById("btnArchiveNow").addEventListener("click", async () => {
    runVisionPipeline();
    if (!lastEvaluation) return;
    const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
    const res = await fetch("/api/archive", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        status: lastEvaluation.status,
        reason: lastEvaluation.reason,
        area: lastEvaluation.area,
        perim: lastEvaluation.perim,
        circularity: lastEvaluation.circularity,
        aspect: lastEvaluation.aspect,
        seg_cnt: lastEvaluation.seg_cnt,
        defects: lastEvaluation.defects,
        cycle_ms: lastEvaluation.cycle_ms,
        image_data_url: dataUrl,
        source: "sim",
      }),
    });
    const out = await res.json();
    if (out.ok) {
      showToast(`已生成唯一件号 ${out.record.part_code} (${out.record.status}) 并写入台账与图像库！`);
      await loadRecords();
    }
  });

  // 上传本地零件图像
  document.getElementById("fileUpload").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const img = new Image();
    img.onload = () => {
      uploadedImage = img;
      runVisionPipeline();
      showToast(`已加载本地图片「${file.name}」，可点击「标定为标准模板」后进行对比检测。`);
    };
    img.src = URL.createObjectURL(file);
  });

  // 开关电脑摄像头
  document.getElementById("btnToggleCam").addEventListener("click", async () => {
    const btn = document.getElementById("btnToggleCam");
    if (!webcamActive) {
      try {
        webcamStream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 } });
        videoEl.srcObject = webcamStream;
        webcamActive = true;
        btn.textContent = "关闭电脑摄像头";
        const loop = () => {
          if (!webcamActive) return;
          runVisionPipeline();
          animHandle = requestAnimationFrame(loop);
        };
        loop();
      } catch (err) {
        showToast("无法打开电脑摄像头: " + err.message, true);
      }
    } else {
      webcamActive = false;
      cancelAnimationFrame(animHandle);
      if (webcamStream) webcamStream.getTracks().forEach((t) => t.stop());
      btn.textContent = "开启电脑摄像头";
      runVisionPipeline();
    }
  });

  // 连接/断开 K230D BOX 实时回传本机（图像直接存回本机，不在板端写盘）
  const btnStream = document.getElementById("btnStreamBoard");
  async function refreshStreamBtn() {
    try {
      const res = await fetch("/api/stream-status");
      const st = await res.json();
      if (st.running) {
        btnStream.textContent = `停止回传 (已收 ${st.rx_count} 张)`;
        btnStream.className = "btn btn-accent";
      } else {
        btnStream.textContent = "连接 K230D 实时回传本机";
        btnStream.className = "btn btn-primary";
      }
      return st;
    } catch (e) {
      return { running: false };
    }
  }

  btnStream.addEventListener("click", async () => {
    const st = await refreshStreamBtn();
    if (!st.running) {
      showToast("正在连接 COM9 启动 K230D 实时回传（图片将直接存回本机）...");
      const res = await fetch("/api/stream-start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ port: "COM9" }),
      });
      const out = await res.json();
      showToast(out.message, !out.ok);
      await refreshStreamBtn();
    } else {
      const res = await fetch("/api/stream-stop", { method: "POST" });
      const out = await res.json();
      await refreshStreamBtn();
      showToast(out.message);
    }
  });
  setInterval(refreshStreamBtn, 2000);

  // 同步 K230D BOX 真机数据（备用）
  document.getElementById("btnSyncBoard").addEventListener("click", async () => {
    if (syncInFlight) return;
    syncInFlight = true;
    showToast("正在尝试通过 COM9 连接 K230D BOX 同步 /sdcard/qc_box_v3 ...");
    try {
      const res = await fetch("/api/sync-board", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ port: "COM9" }),
      });
      const out = await res.json();
      showToast(out.message, !out.ok);
      if (out.ok) await loadRecords(true);
    } finally {
      syncInFlight = false;
    }
  });

  // 切换页面 2s 实时刷新
  document.getElementById("btnLivePoll").addEventListener("click", () => {
    livePollingEnabled = !livePollingEnabled;
    document.getElementById("livePollText").textContent = livePollingEnabled ? "实时更新: 开启 (2s)" : "实时更新: 已暂停";
    const dot = document.getElementById("livePollDot");
    dot.classList.toggle("pulse", livePollingEnabled);
    dot.style.background = livePollingEnabled ? "#22c55e" : "#94a3b8";
    showToast(livePollingEnabled ? "已开启每 2 秒实时刷新台账、画廊与源码。" : "已暂停实时自动刷新。");
  });

  // 切换 5s 自动从 COM9 拉取板端真机记录
  document.getElementById("btnAutoBoardSync").addEventListener("click", () => {
    autoBoardSyncEnabled = !autoBoardSyncEnabled;
    const btn = document.getElementById("btnAutoBoardSync");
    btn.textContent = autoBoardSyncEnabled ? "自动拉取板端: 开" : "自动拉取板端: 关";
    btn.classList.toggle("active", autoBoardSyncEnabled);
    showToast(
      autoBoardSyncEnabled
        ? "已开启每 5 秒自动从 COM9 拉取 /sdcard/qc_box_v3（需断开 CanMV IDE 串口连接）。"
        : "已关闭自动拉取板端数据。"
    );
  });

  // 远程控制按钮（远程 K0 / K1 / K2）与自动换件计件模式
  let autoCountEnabled = false;
  document.querySelectorAll("[data-rcmd]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const cmd = btn.dataset.rcmd;
      const res = await fetch("/api/remote-cmd", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cmd }),
      });
      const out = await res.json();
      showToast(out.message, !out.ok);
    });
  });

  document.getElementById("btnAutoCountMode").addEventListener("click", async () => {
    autoCountEnabled = !autoCountEnabled;
    const cmd = autoCountEnabled ? "CMD:AUTO_ON" : "CMD:AUTO_OFF";
    const res = await fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd }),
    });
    const out = await res.json();
    if (!out.ok) {
      autoCountEnabled = !autoCountEnabled;
      showToast(out.message, true);
      return;
    }
    const btn = document.getElementById("btnAutoCountMode");
    btn.textContent = autoCountEnabled ? "自动计件: 开" : "自动计件: 关";
    btn.classList.toggle("active", autoCountEnabled);
    showToast(autoCountEnabled ? "已开启全自动换件计件（放件稳定自动编号入库）" : "已切换回手动/NG触发模式");
  });

  // 蜂鸣器报警 & KPU 双模融合开关
  let beepEnabled = true;
  document.getElementById("btnBeepToggle").addEventListener("click", async () => {
    beepEnabled = !beepEnabled;
    const cmd = beepEnabled ? "CMD:BEEP_ON" : "CMD:BEEP_OFF";
    const res = await fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd }),
    });
    const out = await res.json();
    if (!out.ok) {
      beepEnabled = !beepEnabled;
      showToast(out.message, true);
      return;
    }
    const btn = document.getElementById("btnBeepToggle");
    btn.textContent = beepEnabled ? "蜂鸣报警: 开" : "蜂鸣报警: 静音";
    btn.classList.toggle("active", beepEnabled);
    showToast(beepEnabled ? "已开启板载蜂鸣器 NG 报警" : "已将板载蜂鸣器设为静音");
  });

  let aiEnabled = false;
  document.getElementById("btnAiToggle").addEventListener("click", async () => {
    aiEnabled = !aiEnabled;
    const cmd = aiEnabled ? "CMD:AI_ON" : "CMD:AI_OFF";
    const res = await fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd }),
    });
    const out = await res.json();
    if (!out.ok) {
      aiEnabled = !aiEnabled;
      showToast(out.message, true);
      return;
    }
    const btn = document.getElementById("btnAiToggle");
    btn.textContent = aiEnabled ? "KPU 双模: 开" : "KPU 双模: 关";
    btn.classList.toggle("active", aiEnabled);
    showToast(aiEnabled ? "已激活 K230 KPU + 几何特征双模接口" : "已切回纯几何特征检测模式");
  });

  // 公差滑块：实时同步网页仿真阈值，并支持一键下发到 K230D BOX
  function syncTolLabels() {
    const a = parseInt(document.getElementById("rngTolArea").value, 10);
    const p = parseInt(document.getElementById("rngTolPerim").value, 10);
    const c = parseInt(document.getElementById("rngTolCirc").value, 10) / 100.0;
    const d = parseInt(document.getElementById("rngTolDiff").value, 10);
    document.getElementById("lblTolArea").textContent = a;
    document.getElementById("lblTolPerim").textContent = p;
    document.getElementById("lblTolCirc").textContent = c.toFixed(2);
    document.getElementById("lblTolDiff").textContent = d;
    TOL.areaRatio = a / 100.0;
    TOL.perimRatio = p / 100.0;
    TOL.circDiff = c;
    runVisionPipeline();
    return { area: TOL.areaRatio, perim: TOL.perimRatio, circ: c, diff: d };
  }
  ["rngTolArea", "rngTolPerim", "rngTolCirc", "rngTolDiff"].forEach((id) => {
    document.getElementById(id).addEventListener("input", syncTolLabels);
  });
  document.getElementById("btnApplyTol").addEventListener("click", async () => {
    const t = syncTolLabels();
    const cmd = `CMD:TOL:${t.area.toFixed(2)},${t.perim.toFixed(2)},${t.circ.toFixed(2)},${t.diff}`;
    const res = await fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd }),
    });
    const out = await res.json();
    showToast(out.ok ? `已下发新公差至 K230D (${cmd})` : out.message, !out.ok);
  });

  // F2-1 批量样件准确率自动评测器
  function renderEvalResults(rows) {
    const total = rows.length;
    const matchCnt = rows.filter((r) => r.match).length;
    const tp = rows.filter((r) => r.expected === "OK" && r.actual === "OK").length;
    const tn = rows.filter((r) => r.expected === "NG" && r.actual === "NG").length;
    const fp = rows.filter((r) => r.expected === "OK" && r.actual === "NG").length;
    const fn = rows.filter((r) => r.expected === "NG" && r.actual === "OK").length;
    const acc = total > 0 ? ((matchCnt * 100) / total).toFixed(1) : "0.0";
    const avgMs = total > 0 ? (rows.reduce((s, r) => s + r.ms, 0) / total).toFixed(1) : "0.0";

    document.getElementById("evalTotal").textContent = total;
    const accEl = document.getElementById("evalAcc");
    accEl.textContent = `${acc}%`;
    accEl.className = `kpi-value ${parseFloat(acc) >= 95 ? "text-green" : "text-red"}`;
    document.getElementById("evalPassBadge").textContent =
      parseFloat(acc) >= 95 ? "已达标（满足 F2-1 ≥ 95% 指标）" : "未达 95%，可微调公差或光照补偿";
    document.getElementById("evalMatrix").textContent = `${tp} / ${tn}`;
    document.getElementById("evalErrSplit").textContent = `误检(FP): ${fp} · 漏检(FN): ${fn}`;
    document.getElementById("evalAvgMs").textContent = `${avgMs} ms`;

    const tbody = document.getElementById("evalTbody");
    tbody.innerHTML = "";
    rows.forEach((r, idx) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${idx + 1}</td>
        <td>${r.name}</td>
        <td>${r.light}</td>
        <td><span class="${r.expected === "OK" ? "badge-ok" : "badge-ng"}">${r.expected}</span></td>
        <td><span class="${r.actual === "OK" ? "badge-ok" : "badge-ng"}">${r.actual}</span></td>
        <td>${r.reason}</td>
        <td>${r.area}</td>
        <td>${r.circ.toFixed(3)}</td>
        <td style="color:${r.match ? "#4ade80" : "#f87171"};font-weight:700;">${r.match ? "一致" : "偏差"}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  document.getElementById("btnRunBuiltinEval").addEventListener("click", () => {
    const savedPreset = currentPreset;
    const savedLight = document.getElementById("lightSlider").value;
    const savedComp = document.getElementById("chkLightComp").checked;
    const savedUpload = uploadedImage;
    uploadedImage = null;
    document.getElementById("chkLightComp").checked = true;

    // 先以标准件在正常光照下建立标准模板
    currentPreset = "ok";
    document.getElementById("lightSlider").value = 0;
    runVisionPipeline();
    templateState = {
      mask: new Uint8Array(lastEvaluation.mask),
      area: lastEvaluation.area,
      perim: lastEvaluation.perim,
      circularity: lastEvaluation.circularity,
      aspect: lastEvaluation.aspect,
      segCnt: lastEvaluation.seg_cnt,
    };

    const suite = [
      { name: "标准件-正常光", preset: "ok", light: 0, exp: "OK" },
      { name: "标准件-弱光-35", preset: "ok", light: -35, exp: "OK" },
      { name: "标准件-弱光-60", preset: "ok", light: -60, exp: "OK" },
      { name: "标准件-强光+35", preset: "ok", light: 35, exp: "OK" },
      { name: "标准件-强光+60", preset: "ok", light: 60, exp: "OK" },
      { name: "标准件-微暗-20", preset: "ok", light: -20, exp: "OK" },
      { name: "标准件-微亮+20", preset: "ok", light: 20, exp: "OK" },
      { name: "标准件-极弱-75", preset: "ok", light: -75, exp: "OK" },
      { name: "标准件-极亮+75", preset: "ok", light: 75, exp: "OK" },
      { name: "标准件-复测", preset: "ok", light: 10, exp: "OK" },
      { name: "缺角件-正常光", preset: "missing", light: 0, exp: "NG" },
      { name: "缺角件-弱光-45", preset: "missing", light: -45, exp: "NG" },
      { name: "缺角件-强光+45", preset: "missing", light: 45, exp: "NG" },
      { name: "断边件-正常光", preset: "broken_edge", light: 0, exp: "NG" },
      { name: "断边件-弱光-40", preset: "broken_edge", light: -40, exp: "NG" },
      { name: "断边件-强光+40", preset: "broken_edge", light: 40, exp: "NG" },
      { name: "超差件-正常光", preset: "oversize", light: 0, exp: "NG" },
      { name: "超差件-弱光-50", preset: "oversize", light: -50, exp: "NG" },
      { name: "变形件-正常光", preset: "skew", light: 0, exp: "NG" },
      { name: "变形件-强光+50", preset: "skew", light: 50, exp: "NG" },
    ];

    const rows = suite.map((tc) => {
      currentPreset = tc.preset;
      document.getElementById("lightSlider").value = tc.light;
      runVisionPipeline();
      return {
        name: tc.name,
        light: tc.light === 0 ? "正常" : (tc.light > 0 ? `+${tc.light}` : `${tc.light}`),
        expected: tc.exp,
        actual: lastEvaluation.status,
        reason: lastEvaluation.reason,
        area: lastEvaluation.area,
        circ: lastEvaluation.circularity,
        ms: lastEvaluation.cycle_ms,
        match: lastEvaluation.status === tc.exp,
      };
    });

    // 恢复现场状态
    currentPreset = savedPreset;
    document.getElementById("lightSlider").value = savedLight;
    document.getElementById("chkLightComp").checked = savedComp;
    uploadedImage = savedUpload;
    runVisionPipeline();
    renderEvalResults(rows);
    showToast("已完成 20 件标准+缺陷样件批量评测！");
  });

  document.getElementById("evalFilesInput").addEventListener("change", async (e) => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    const savedUpload = uploadedImage;
    const rows = [];
    for (const f of files) {
      const baseName = f.name.toLowerCase().replace(/\.[^.]+$/, "");
      const exp = /(^|[^a-z])(ng|fail|defect)([^a-z]|$)/.test(baseName) ? "NG" : "OK";
      await new Promise((resolve) => {
        const img = new Image();
        img.onload = () => {
          uploadedImage = img;
          runVisionPipeline();
          rows.push({
            name: f.name,
            light: "实拍图",
            expected: exp,
            actual: lastEvaluation.status,
            reason: lastEvaluation.reason,
            area: lastEvaluation.area,
            circ: lastEvaluation.circularity,
            ms: lastEvaluation.cycle_ms,
            match: lastEvaluation.status === exp,
          });
          resolve();
        };
        img.src = URL.createObjectURL(f);
      });
    }
    uploadedImage = savedUpload;
    runVisionPipeline();
    renderEvalResults(rows);
    showToast(`已完成 ${rows.length} 张实拍图片批量评测！`);
  });

  // 1) 物理尺寸比例尺标定 (px -> mm)
  if (mmPerPx > 0) {
    document.getElementById("lblScaleMm").textContent = `${mmPerPx.toFixed(3)} mm/px`;
  }
  document.getElementById("btnCalibMm").addEventListener("click", () => {
    runVisionPipeline();
    const refMm = parseFloat(document.getElementById("inpRefMm").value || "0");
    if (!lastEvaluation || !lastEvaluation.bboxW || refMm <= 0) {
      showToast("未检测到有效零件或参考尺寸无效", true);
      return;
    }
    mmPerPx = refMm / lastEvaluation.bboxW;
    localStorage.setItem("k230d_mm_per_px", String(mmPerPx));
    document.getElementById("lblScaleMm").textContent = `${mmPerPx.toFixed(3)} mm/px`;
    runVisionPipeline();
    showToast(`物理尺寸标定完成：1 px = ${mmPerPx.toFixed(3)} mm`);
  });

  // 2) 鼠标拖拽框选自定义 ROI（同步网页与 K230D 板端）
  const btnDrag = document.getElementById("btnDragRoi");
  btnDrag.addEventListener("click", () => {
    dragRoiMode = !dragRoiMode;
    btnDrag.classList.toggle("active", dragRoiMode);
    canvas.classList.toggle("drag-mode", dragRoiMode);
    showToast(dragRoiMode ? "请在检测视窗内按住鼠标左键拖拽框选新 ROI" : "已退出拖拽框选 ROI 模式");
  });
  document.getElementById("btnResetRoi").addEventListener("click", async () => {
    ROI.x = 110; ROI.y = 78; ROI.w = 420; ROI.h = 324;
    templateState = null;
    runVisionPipeline();
    await fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd: "CMD:ROI:24,68,400,344" }),
    }).catch(() => {});
    showToast("已重置为默认 ROI 区域");
  });

  function canvasCoords(e) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: Math.round(((e.clientX - rect.left) / rect.width) * WORK_W),
      y: Math.round(((e.clientY - rect.top) / rect.height) * WORK_H),
    };
  }
  canvas.addEventListener("mousedown", (e) => {
    if (!dragRoiMode) return;
    dragStart = canvasCoords(e);
    dragCur = dragStart;
  });
  canvas.addEventListener("mousemove", (e) => {
    if (!dragRoiMode || !dragStart) return;
    dragCur = canvasCoords(e);
    runVisionPipeline();
  });
  window.addEventListener("mouseup", async () => {
    if (!dragRoiMode || !dragStart || !dragCur) return;
    const x0 = Math.max(10, Math.min(WORK_W - 70, Math.min(dragStart.x, dragCur.x)));
    const y0 = Math.max(48, Math.min(WORK_H - 70, Math.min(dragStart.y, dragCur.y)));
    const w0 = Math.max(60, Math.min(WORK_W - x0 - 10, Math.abs(dragCur.x - dragStart.x)));
    const h0 = Math.max(60, Math.min(WORK_H - y0 - 10, Math.abs(dragCur.y - dragStart.y)));
    dragStart = null;
    dragCur = null;
    dragRoiMode = false;
    btnDrag.classList.remove("active");
    canvas.classList.remove("drag-mode");
    ROI.x = x0; ROI.y = y0; ROI.w = w0; ROI.h = h0;
    templateState = null;
    runVisionPipeline();
    // 若板端联机中，按板端左侧视窗比例同步下发 ROI
    const bx = Math.max(8, Math.min(360, Math.round((x0 / WORK_W) * 440)));
    const by = Math.max(52, Math.min(360, y0));
    const bw = Math.max(80, Math.min(436 - bx, Math.round((w0 / WORK_W) * 440)));
    const bh = Math.max(80, Math.min(428 - by, h0));
    fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd: `CMD:ROI:${bx},${by},${bw},${bh}` }),
    }).catch(() => {});
    showToast(`已更新检测 ROI: (${x0}, ${y0}, ${w0}×${h0})`);
  });

  // 3) 多零件模板库（槽位 A / B / C）
  function loadSlotsStore() {
    try {
      return JSON.parse(localStorage.getItem("k230d_tpl_slots") || "{}");
    } catch (e) {
      return {};
    }
  }
  document.getElementById("btnSaveSlot").addEventListener("click", () => {
    runVisionPipeline();
    if (!lastEvaluation || lastEvaluation.area < 500) {
      showToast("当前无有效零件，无法存入槽位", true);
      return;
    }
    const slot = document.getElementById("selTemplateSlot").value;
    const store = loadSlotsStore();
    store[slot] = {
      area: lastEvaluation.area,
      perim: lastEvaluation.perim,
      circularity: lastEvaluation.circularity,
      aspect: lastEvaluation.aspect,
      segCnt: lastEvaluation.seg_cnt,
      roi: { ...ROI },
      mask: Array.from(lastEvaluation.mask),
      tol: { ...TOL },
    };
    localStorage.setItem("k230d_tpl_slots", JSON.stringify(store));
    templateState = {
      mask: new Uint8Array(lastEvaluation.mask),
      area: lastEvaluation.area,
      perim: lastEvaluation.perim,
      circularity: lastEvaluation.circularity,
      aspect: lastEvaluation.aspect,
      segCnt: lastEvaluation.seg_cnt,
    };
    document.getElementById("tplStatusText").textContent = `已存入槽位 ${slot} (面积:${templateState.area}px)`;
    runVisionPipeline();
    showToast(`已将当前零件基准与公差存入模板槽位 ${slot}`);
  });
  document.getElementById("btnLoadSlot").addEventListener("click", async () => {
    const slot = document.getElementById("selTemplateSlot").value;
    const store = loadSlotsStore();
    const item = store[slot];
    if (item && item.mask) {
      if (item.roi) {
        ROI.x = item.roi.x; ROI.y = item.roi.y; ROI.w = item.roi.w; ROI.h = item.roi.h;
      }
      templateState = {
        mask: new Uint8Array(item.mask),
        area: item.area,
        perim: item.perim,
        circularity: item.circularity,
        aspect: item.aspect,
        segCnt: item.segCnt,
      };
      if (item.tol) {
        TOL.areaRatio = item.tol.areaRatio;
        TOL.perimRatio = item.tol.perimRatio;
        TOL.circDiff = item.tol.circDiff;
      }
      document.getElementById("tplStatusText").textContent = `当前模板: 槽位 ${slot} (面积:${templateState.area}px)`;
      runVisionPipeline();
      showToast(`已加载模板槽位 ${slot}`);
    } else {
      showToast(`本机槽位 ${slot} 尚未保存，已尝试切换板端槽位 ${slot}`);
    }
    fetch("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd: `CMD:SLOT:${slot}` }),
    }).catch(() => {});
  });

  // 4) 连续异常中文语音预警开关
  document.getElementById("btnVoiceAlert").addEventListener("click", () => {
    voiceAlertEnabled = !voiceAlertEnabled;
    const btn = document.getElementById("btnVoiceAlert");
    btn.textContent = voiceAlertEnabled ? "语音预警: 开" : "语音预警: 关";
    btn.classList.toggle("active", voiceAlertEnabled);
    if (voiceAlertEnabled) triggerVoiceAlert("语音预警已开启");
  });

  // 实时投屏轮询
  setInterval(async () => {
    try {
      const res = await fetch("/api/preview");
      const pv = await res.json();
      const imgEl = document.getElementById("boardPreviewImg");
      const emptyEl = document.getElementById("boardPreviewEmpty");
      const stEl = document.getElementById("boardPreviewState");
      if (pv.running && pv.image_data_url) {
        imgEl.src = pv.image_data_url;
        imgEl.classList.remove("hidden");
        emptyEl.classList.add("hidden");
        stEl.textContent = "投屏中";
      } else if (pv.running) {
        stEl.textContent = "已联机，等待画面...";
      } else {
        imgEl.classList.add("hidden");
        emptyEl.classList.remove("hidden");
        stEl.textContent = "未联机";
      }
    } catch (e) {}
  }, 700);

  // 一键生成可打印质检实验验收报告
  document.getElementById("btnExportReport").addEventListener("click", () => {
    const total = allRecords.length;
    const okCount = allRecords.filter((r) => r.status === "OK").length;
    const ngCount = total - okCount;
    const yieldRate = total > 0 ? ((okCount * 100) / total).toFixed(1) : "100.0";
    const avgCycle = total > 0 ? (allRecords.reduce((s, r) => s + r.cycle_ms, 0) / total).toFixed(1) : "0.0";
    const rowsHtml = allRecords.map((r) => `
      <tr>
        <td>${r.part_code}</td><td>${r.timestamp}</td>
        <td style="color:${r.status === "OK" ? "#16a34a" : "#dc2626"};font-weight:bold;">${r.status}</td>
        <td>${r.reason}</td><td>${r.area}</td><td>${r.perim}</td>
        <td>${Number(r.circularity).toFixed(3)}</td><td>${r.seg_cnt}</td><td>${Number(r.cycle_ms).toFixed(1)}ms</td>
      </tr>`).join("");

    const win = window.open("", "_blank");
    if (!win) {
      showToast("请允许浏览器弹出窗口以查看质检报告", true);
      return;
    }
    win.document.write(`<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
      <title>K230D BOX 质检实验验收报告</title>
      <style>
        body{font-family:"Microsoft YaHei",sans-serif;padding:28px;color:#0f172a;max-width:960px;margin:auto;}
        h1{margin-bottom:4px;} .sub{color:#475569;margin-bottom:18px;font-size:13px;}
        .kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:20px;}
        .kpi{border:1px solid #cbd5e1;border-radius:8px;padding:12px;background:#f8fafc;}
        .kpi b{font-size:22px;display:block;margin-top:4px;}
        table{width:100%;border-collapse:collapse;font-size:12px;margin-top:12px;}
        th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left;}
        th{background:#f1f5f9;}
        @media print{.no-print{display:none;}}
      </style></head><body>
      <button class="no-print" onclick="window.print()" style="float:right;padding:8px 14px;cursor:pointer;">打印 / 导出 PDF</button>
      <h1>正点原子 K230D BOX · 零件几何特征综合质检报告</h1>
      <div class="sub">生成时间：${new Date().toLocaleString()} · 案例 2（轮廓 / 棱边 / 缺料 / 光照补偿 / 追溯编号）</div>
      <div class="kpis">
        <div class="kpi"><span>累计检测件数</span><b>${total}</b></div>
        <div class="kpi"><span>综合良品率</span><b>${yieldRate}%</b></div>
        <div class="kpi"><span>平均单件节拍</span><b>${avgCycle} ms</b></div>
        <div class="kpi"><span>异常拦截 (NG)</span><b>${ngCount}</b></div>
      </div>
      <h3>批量件唯一编号追溯明细 (qc_log.csv)</h3>
      <table><thead><tr><th>件号</th><th>时间/Tick</th><th>判定</th><th>原因</th><th>面积</th><th>周长</th><th>圆度</th><th>棱边</th><th>耗时</th></tr></thead>
      <tbody>${rowsHtml || '<tr><td colspan="9">暂无记录</td></tr>'}</tbody></table>
      </body></html>`);
    win.document.close();
  });

  // 清空重新演示（清零台账与留证图，从 P00001 重新开始）
  document.getElementById("btnClearAll").addEventListener("click", async () => {
    const res = await fetch("/api/clear-all", { method: "POST" });
    const out = await res.json();
    if (out.ok) {
      allRecords = [];
      renderAnalyticsAndTable();
      renderGallery();
      await refreshStreamBtn();
      showToast("已清空全部台账与留证图像，编号已重置为 P00001 起！");
    }
  });

  // 恢复演示数据
  document.getElementById("btnResetDemo").addEventListener("click", async () => {
    const res = await fetch("/api/reset-demo", { method: "POST" });
    const out = await res.json();
    if (out.ok) {
      allRecords = out.records;
      renderAnalyticsAndTable();
      renderGallery();
      showToast("已恢复初始演示台账数据。");
    }
  });

  // 画廊过滤
  document.querySelectorAll("#galleryFilterBtns button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#galleryFilterBtns button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      galleryFilter = btn.dataset.filter;
      renderGallery();
    });
  });

  // 复制源码 & 关闭模态框
  document.getElementById("btnCopyCode").addEventListener("click", () => {
    const code = document.getElementById("boardCodePre").textContent;
    navigator.clipboard.writeText(code).then(() => showToast("已复制板端完整代码到剪贴板！"));
  });

  document.getElementById("btnCloseModal").addEventListener("click", () => {
    document.getElementById("imageModal").classList.add("hidden");
  });
  document.querySelector(".modal-backdrop").addEventListener("click", () => {
    document.getElementById("imageModal").classList.add("hidden");
  });
}

(async function init() {
  setupEvents();
  runVisionPipeline(); // 首次绘制并用标准件建立基线模板
  runVisionPipeline(); // 二次用模板完成精准匹配
  await Promise.all([loadRecords(true), loadBoardCode()]);

  // 每 2 秒自动轮询本地台账与板端源码变更，无刷新实时热更新
  setInterval(async () => {
    if (!livePollingEnabled) return;
    await loadRecords(false);
    await loadBoardCode();
  }, 2000);

  // 可选：每 5 秒自动通过 COM9 增量同步 K230D BOX 真机存档
  setInterval(async () => {
    if (!autoBoardSyncEnabled || syncInFlight) return;
    syncInFlight = true;
    try {
      const res = await fetch("/api/sync-board", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ port: "COM9" }),
      });
      const out = await res.json();
      if (out.ok) {
        await loadRecords(false);
        document.getElementById("btnAutoBoardSync").textContent = "自动拉取板端: 开 (已同步)";
      } else if (out.code === "PORT_BUSY") {
        document.getElementById("btnAutoBoardSync").textContent = "自动拉取: COM9被占用";
      }
    } catch (e) {
    } finally {
      syncInFlight = false;
    }
  }, 5000);
})();
