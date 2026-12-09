export const WORK_W = 1280;
export const WORK_H = 960;

export function createDefaultRoi() {
  return { x: 220, y: 156, w: 840, h: 648 };
}

// 模块级 TypedArray 缓冲池（按 2x2 池化分析分辨率 sw*sh 分配，匹配 K230D 端侧架构）
const _roiPools = new Map();
function getRoiPool(sw, sh) {
  const len = sw * sh;
  const cw = sw >> 1;
  const ch = sh >> 1;
  const key = `${sw}x${sh}`;
  let p = _roiPools.get(key);
  if (!p) {
    p = {
      gray: new Uint8Array(len),
      norm: new Uint8Array(len),
      mask: new Uint8Array(len),
      warped: new Uint8Array(len),
      coarseCur: new Uint8Array(cw * ch),
      coarseTpl: new Uint8Array(cw * ch),
      coarseTmp: new Uint8Array(cw * ch),
      histRaw: new Uint32Array(64),
    };
    _roiPools.set(key, p);
  }
  return p;
}

export function extractStraightSegments(mask, rw, rh, bounds = null, scaleDiv = 1) {
  const segs = [];
  const MIN_LEN = Math.max(24, Math.round(96 / scaleDiv));
  const MAX_GAP = Math.max(2, Math.round(3 / scaleDiv));
  const MERGE_DIST = Math.max(6, Math.round(16 / scaleDiv));
  const yStart = bounds ? Math.max(3, bounds.by0 - 2) : 3;
  const yEnd = bounds ? Math.min(rh - 3, bounds.by1 + 3) : rh - 3;
  const xStart = bounds ? Math.max(2, bounds.bx0 - 2) : 2;
  const xEnd = bounds ? Math.min(rw - 2, bounds.bx1 + 3) : rw - 2;
  const vxStart = bounds ? Math.max(3, bounds.bx0 - 2) : 3;
  const vxEnd = bounds ? Math.min(rw - 3, bounds.bx1 + 3) : rw - 3;
  const vyStart = bounds ? Math.max(2, bounds.by0 - 2) : 2;
  const vyEnd = bounds ? Math.min(rh - 2, bounds.by1 + 3) : rh - 2;

  for (let y = yStart; y < yEnd; y++) {
    const rowOff = y * rw;
    let topStart = -1, topEnd = -1, topGap = 0;
    let botStart = -1, botEnd = -1, botGap = 0;
    for (let x = xStart; x < xEnd; x++) {
      const p = rowOff + x;
      const mUp = mask[p - rw];
      const mCur = mask[p];
      const mDn = mask[p + rw];
      const isTop =
        (mUp && !mask[p - 2 * rw]) ||
        (mCur && !mUp) ||
        (mDn && !mCur);
      if (isTop) {
        if (topStart < 0) topStart = x;
        topEnd = x;
        topGap = 0;
      } else if (topStart >= 0) {
        topGap++;
        if (topGap > MAX_GAP) {
          if (topEnd - topStart >= MIN_LEN) segs.push({ dir: "h", x1: topStart, y1: y, x2: topEnd, y2: y });
          topStart = -1;
          topGap = 0;
        }
      }

      const isBot =
        (mUp && !mCur) ||
        (mCur && !mDn) ||
        (mDn && !mask[p + 2 * rw]);
      if (isBot) {
        if (botStart < 0) botStart = x;
        botEnd = x;
        botGap = 0;
      } else if (botStart >= 0) {
        botGap++;
        if (botGap > MAX_GAP) {
          if (botEnd - botStart >= MIN_LEN) segs.push({ dir: "h", x1: botStart, y1: y, x2: botEnd, y2: y });
          botStart = -1;
          botGap = 0;
        }
      }
    }
    if (topStart >= 0 && topEnd - topStart >= MIN_LEN) segs.push({ dir: "h", x1: topStart, y1: y, x2: topEnd, y2: y });
    if (botStart >= 0 && botEnd - botStart >= MIN_LEN) segs.push({ dir: "h", x1: botStart, y1: y, x2: botEnd, y2: y });
  }

  for (let x = vxStart; x < vxEnd; x++) {
    let leftStart = -1, leftEnd = -1, leftGap = 0;
    let rightStart = -1, rightEnd = -1, rightGap = 0;
    for (let y = vyStart; y < vyEnd; y++) {
      const p = y * rw + x;
      const mCur = mask[p];
      const isLeft =
        (mask[p - 1] && !mask[p - 2]) ||
        (mCur && !mask[p - 1]) ||
        (mask[p + 1] && !mCur);
      if (isLeft) {
        if (leftStart < 0) leftStart = y;
        leftEnd = y;
        leftGap = 0;
      } else if (leftStart >= 0) {
        leftGap++;
        if (leftGap > MAX_GAP) {
          if (leftEnd - leftStart >= MIN_LEN) segs.push({ dir: "v", x1: x, y1: leftStart, x2: x, y2: leftEnd });
          leftStart = -1;
          leftGap = 0;
        }
      }

      const isRight =
        (mask[p - 1] && !mCur) ||
        (mCur && !mask[p + 1]) ||
        (mask[p + 1] && !mask[p + 2]);
      if (isRight) {
        if (rightStart < 0) rightStart = y;
        rightEnd = y;
        rightGap = 0;
      } else if (rightStart >= 0) {
        rightGap++;
        if (rightGap > MAX_GAP) {
          if (rightEnd - rightStart >= MIN_LEN) segs.push({ dir: "v", x1: x, y1: rightStart, x2: x, y2: rightEnd });
          rightStart = -1;
          rightGap = 0;
        }
      }
    }
    if (leftStart >= 0 && leftEnd - leftStart >= MIN_LEN) segs.push({ dir: "v", x1: x, y1: leftStart, x2: x, y2: leftEnd });
    if (rightStart >= 0 && rightEnd - rightStart >= MIN_LEN) segs.push({ dir: "v", x1: x, y1: rightStart, x2: x, y2: rightEnd });
  }

  const merged = segs.map((s) => ({ ...s }));
  let changed = true;
  while (changed) {
    changed = false;
    for (let i = 0; i < merged.length; i++) {
      const a = merged[i];
      for (let j = i + 1; j < merged.length; j++) {
        const b = merged[j];
        if (a.dir !== b.dir) continue;
        const canMerge =
          a.dir === "h"
            ? Math.abs(a.y1 - b.y1) <= MERGE_DIST && Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1) >= -MERGE_DIST
            : Math.abs(a.x1 - b.x1) <= MERGE_DIST && Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1) >= -MERGE_DIST;
        if (canMerge) {
          if (a.dir === "h") {
            const ym = Math.round((a.y1 + b.y1) * 0.5);
            a.x1 = Math.min(a.x1, b.x1);
            a.x2 = Math.max(a.x2, b.x2);
            a.y1 = ym;
            a.y2 = ym;
          } else {
            const xm = Math.round((a.x1 + b.x1) * 0.5);
            a.y1 = Math.min(a.y1, b.y1);
            a.y2 = Math.max(a.y2, b.y2);
            a.x1 = xm;
            a.x2 = xm;
          }
          merged.splice(j, 1);
          changed = true;
          break;
        }
      }
      if (changed) break;
    }
  }
  return merged.map(({ x1, y1, x2, y2 }) => ({ x1, y1, x2, y2 }));
}

export function drawCornerRoi(c, x, y, w, h, color) {
  c.strokeStyle = "rgba(139, 147, 166, 0.35)";
  c.lineWidth = 1.5;
  c.strokeRect(x, y, w, h);
  const len = 32;
  c.strokeStyle = color;
  c.lineWidth = 4;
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

let _gridOverlayCanvas = null;
function getGridOverlayCanvas() {
  if (_gridOverlayCanvas || typeof document === "undefined") return _gridOverlayCanvas;
  const c = document.createElement("canvas");
  c.width = WORK_W;
  c.height = WORK_H;
  const ctx = c.getContext("2d");
  if (!ctx) return null;
  const rad = ctx.createRadialGradient(WORK_W * 0.5, WORK_H * 0.48, 160, WORK_W * 0.5, WORK_H * 0.5, WORK_W * 0.72);
  rad.addColorStop(0, "rgba(255, 255, 255, 0.08)");
  rad.addColorStop(0.7, "rgba(255, 255, 255, 0.0)");
  rad.addColorStop(1, "rgba(15, 23, 42, 0.14)");
  ctx.fillStyle = rad;
  ctx.fillRect(0, 0, WORK_W, WORK_H);

  ctx.strokeStyle = "rgba(15, 23, 42, 0.035)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let gx = 0; gx <= WORK_W; gx += 64) {
    ctx.moveTo(gx, 0);
    ctx.lineTo(gx, WORK_H);
  }
  for (let gy = 0; gy <= WORK_H; gy += 64) {
    ctx.moveTo(0, gy);
    ctx.lineTo(WORK_W, gy);
  }
  ctx.stroke();
  _gridOverlayCanvas = c;
  return c;
}

export function renderSceneToSource(srcCtx, { preset, lightBias, uploadedImage, webcamActive, videoEl, roi, fastEval = false }) {
  if (webcamActive && videoEl && videoEl.readyState >= 2) {
    srcCtx.drawImage(videoEl, 0, 0, WORK_W, WORK_H);
    return;
  }
  if (uploadedImage) {
    srcCtx.fillStyle = "#d9e1ec";
    if (fastEval) {
      srcCtx.fillRect(roi.x, roi.y, roi.w, roi.h);
    } else {
      srcCtx.fillRect(0, 0, WORK_W, WORK_H);
    }
    const scale = Math.min((roi.w - 80) / uploadedImage.width, (roi.h - 80) / uploadedImage.height);
    const dw = uploadedImage.width * scale;
    const dh = uploadedImage.height * scale;
    srcCtx.drawImage(uploadedImage, (WORK_W - dw) / 2, (WORK_H - dh) / 2, dw, dh);
    return;
  }

  const bgVal = Math.max(46, Math.min(248, 216 + lightBias));
  srcCtx.fillStyle = `rgb(${bgVal}, ${Math.min(255, bgVal + 3)}, ${Math.min(255, bgVal + 8)})`;
  if (fastEval) {
    srcCtx.fillRect(roi.x, roi.y, roi.w, roi.h);
  } else {
    srcCtx.fillRect(0, 0, WORK_W, WORK_H);
    const gridOv = getGridOverlayCanvas();
    if (gridOv) srcCtx.drawImage(gridOv, 0, 0);
  }

  const partVal = Math.max(14, Math.min(180, 50 + Math.round(lightBias * 0.62)));

  const cx = preset === "shifted_ok" ? 678 : 640;
  const cy = preset === "shifted_ok" ? 454 : 480;
  const rotRad = preset === "shifted_ok" ? (14 * Math.PI) / 180 : 0;
  let pw = 460;
  let ph = 332;
  if (preset === "oversize") {
    pw = 350;
    ph = 256;
  } else if (preset === "skew") {
    pw = 500;
    ph = 220;
  }

  if (rotRad !== 0) {
    srcCtx.save();
    srcCtx.translate(cx, cy);
    srcCtx.rotate(rotRad);
    srcCtx.translate(-cx, -cy);
  }

  const x0 = cx - pw / 2;
  const y0 = cy - ph / 2;
  const boreR = preset === "skew" ? 56 : 48;

  const tracePartPath = () => {
    srcCtx.beginPath();
    if (preset === "broken_edge") {
      srcCtx.moveTo(x0, y0);
      srcCtx.lineTo(x0 + pw, y0);
      srcCtx.lineTo(x0 + pw, y0 + ph);
      srcCtx.lineTo(x0 + pw * 0.68, y0 + ph);
      srcCtx.lineTo(x0 + pw * 0.56, y0 + ph - 76);
      srcCtx.lineTo(x0 + pw * 0.36, y0 + ph - 76);
      srcCtx.lineTo(x0 + pw * 0.28, y0 + ph);
      srcCtx.lineTo(x0, y0 + ph);
      srcCtx.closePath();
    } else if (preset === "missing") {
      srcCtx.moveTo(x0, y0);
      srcCtx.lineTo(x0 + pw - 124, y0);
      srcCtx.lineTo(x0 + pw - 124, y0 + 108);
      srcCtx.lineTo(x0 + pw, y0 + 108);
      srcCtx.lineTo(x0 + pw, y0 + ph);
      srcCtx.lineTo(x0, y0 + ph);
      srcCtx.closePath();
    } else {
      srcCtx.rect(x0, y0, pw, ph);
    }
  };

  if (!fastEval) {
    // 轻量平移投影（无 CPU shadowBlur 高斯核开销）
    srcCtx.save();
    srcCtx.translate(4, 5);
    tracePartPath();
    srcCtx.fillStyle = "rgba(15, 23, 42, 0.11)";
    srcCtx.fill();
    srcCtx.restore();
  }

  tracePartPath();
  srcCtx.fillStyle = `rgb(${partVal}, ${partVal + 5}, ${partVal + 12})`;
  srcCtx.fill();

  if (!fastEval) {
    srcCtx.save();
    tracePartPath();
    srcCtx.clip();
    const metalGrad = srcCtx.createLinearGradient(x0, y0, x0 + pw, y0 + ph);
    metalGrad.addColorStop(0, `rgb(${partVal + 14}, ${partVal + 19}, ${partVal + 28})`);
    metalGrad.addColorStop(0.45, `rgb(${partVal}, ${partVal + 5}, ${partVal + 12})`);
    metalGrad.addColorStop(1, `rgb(${Math.max(8, partVal - 10)}, ${Math.max(10, partVal - 5)}, ${partVal + 2})`);
    srcCtx.fillStyle = metalGrad;
    srcCtx.fillRect(x0 - 4, y0 - 4, pw + 8, ph + 8);

    srcCtx.fillStyle = "rgba(255, 255, 255, 0.035)";
    for (let sy = y0; sy < y0 + ph; sy += 12) {
      srcCtx.fillRect(x0, sy, pw, 1);
    }

    tracePartPath();
    srcCtx.strokeStyle = "rgba(226, 232, 240, 0.22)";
    srcCtx.lineWidth = 3;
    srcCtx.stroke();
    srcCtx.restore();
  }

  // 中心通孔与内倒角
  srcCtx.fillStyle = `rgb(${bgVal}, ${Math.min(255, bgVal + 3)}, ${Math.min(255, bgVal + 8)})`;
  srcCtx.beginPath();
  srcCtx.arc(cx, cy, boreR, 0, Math.PI * 2);
  srcCtx.fill();
  if (!fastEval) {
    srcCtx.strokeStyle = `rgba(${Math.min(255, partVal + 70)}, ${Math.min(255, partVal + 76)}, ${Math.min(255, partVal + 88)}, 0.45)`;
    srcCtx.lineWidth = 3;
    srcCtx.stroke();
  }

  if (rotRad !== 0) {
    srcCtx.restore();
  }
}

function normalizeRad(rad) {
  let a = rad % Math.PI;
  if (a >= Math.PI / 2) a -= Math.PI;
  if (a < -Math.PI / 2) a += Math.PI;
  return a;
}

function computeMaskMoments(mask, rw, rh, area, sumX, sumY, bx0, by0, bx1, by1) {
  if (area <= 0 || bx1 < bx0 || by1 < by0) {
    return { cx: rw * 0.5, cy: rh * 0.5, angleRad: 0, orientedAspect: 1 };
  }
  const cx = sumX / area;
  const cy = sumY / area;
  let mu20 = 0;
  let mu02 = 0;
  let mu11 = 0;
  for (let y = by0; y <= by1; y++) {
    const dy = y - cy;
    const rowOff = y * rw;
    for (let x = bx0; x <= bx1; x++) {
      if (mask[rowOff + x]) {
        const dx = x - cx;
        mu20 += dx * dx;
        mu02 += dy * dy;
        mu11 += dx * dy;
      }
    }
  }
  const angleRad = 0.5 * Math.atan2(2 * mu11, mu20 - mu02);
  const c = Math.cos(angleRad);
  const s = Math.sin(angleRad);
  let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
  for (let y = by0; y <= by1; y++) {
    const dy = y - cy;
    const rowOff = y * rw;
    for (let x = bx0; x <= bx1; x++) {
      if (mask[rowOff + x]) {
        const dx = x - cx;
        const u = dx * c + dy * s;
        const v = -dx * s + dy * c;
        if (u < minU) minU = u;
        if (u > maxU) maxU = u;
        if (v < minV) minV = v;
        if (v > maxV) maxV = v;
      }
    }
  }
  const du = maxU > minU ? maxU - minU + 1 : 1;
  const dv = maxV > minV ? maxV - minV + 1 : 1;
  return { cx, cy, angleRad, orientedAspect: Math.max(du, dv) / Math.max(1, Math.min(du, dv)) };
}

function downsampleMask2x2(src, rw, rh, dst) {
  const cw = rw >> 1;
  const ch = rh >> 1;
  for (let cy = 0; cy < ch; cy++) {
    const r0 = (cy << 1) * rw;
    const dOff = cy * cw;
    for (let cx = 0; cx < cw; cx++) {
      dst[dOff + cx] = src[r0 + (cx << 1)];
    }
  }
  return dst;
}

function warpMaskToTemplate(srcMask, rw, rh, srcCx, srcCy, dstCx, dstCy, rotRad, outBuf = null) {
  const out = outBuf || new Uint8Array(rw * rh);
  out.fill(0);
  if (Math.abs(rotRad) < 1e-4) {
    const ox = Math.round(srcCx - dstCx);
    const oy = Math.round(srcCy - dstCy);
    const yStart = Math.max(0, -oy);
    const yEnd = Math.min(rh, rh - oy);
    const xStart = Math.max(0, -ox);
    const xEnd = Math.min(rw, rw - ox);
    for (let y = yStart; y < yEnd; y++) {
      const syOff = (y + oy) * rw + ox;
      const dyOff = y * rw;
      for (let x = xStart; x < xEnd; x++) {
        out[dyOff + x] = srcMask[syOff + x];
      }
    }
    return out;
  }
  const c = Math.cos(rotRad);
  const s = Math.sin(rotRad);
  for (let y = 0; y < rh; y++) {
    const dy = y - dstCy;
    let rowX = srcCx + (-dstCx) * c - dy * s + 0.5;
    let rowY = srcCy + (-dstCx) * s + dy * c + 0.5;
    const rowOff = y * rw;
    for (let x = 0; x < rw; x++) {
      const sx = rowX | 0;
      const sy = rowY | 0;
      if (sx >= 0 && sx < rw && sy >= 0 && sy < rh) {
        out[rowOff + x] = srcMask[sy * rw + sx];
      }
      rowX += c;
      rowY += s;
    }
  }
  return out;
}

function countMaskDiff(a, b) {
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff += a[i] ^ b[i];
  }
  return diff;
}

function computeMaskStraightnessPx(mask, rw, rh, segs, scaleDiv = 1) {
  if (!segs || !segs.length) return 0.0;
  let maxResidual = 0.0;
  const N_SAMPLES = 18;
  const SEARCH_R = Math.max(4, Math.round(14 / scaleDiv));
  const MIN_SEG = Math.max(18, Math.round(48 / scaleDiv));

  for (let si = 0; si < segs.length; si++) {
    const seg = segs[si];
    const dx = seg.x2 - seg.x1;
    const dy = seg.y2 - seg.y1;
    const len = Math.hypot(dx, dy);
    if (len < MIN_SEG) continue;
    const nx = -dy / len;
    const ny = dx / len;
    const devs = [];

    for (let k = 1; k <= N_SAMPLES; k++) {
      const t = k / (N_SAMPLES + 1);
      const px = seg.x1 + dx * t;
      const py = seg.y1 + dy * t;
      let hitOffset = null;
      for (let d = 0; d <= SEARCH_R; d++) {
        const candidates = d === 0 ? [0] : [d, -d];
        for (const off of candidates) {
          const sx = Math.round(px + nx * off);
          const sy = Math.round(py + ny * off);
          if (sx >= 1 && sx < rw - 1 && sy >= 1 && sy < rh - 1) {
            const p = sy * rw + sx;
            if (mask[p] && (!mask[p - 1] || !mask[p + 1] || !mask[p - rw] || !mask[p + rw])) {
              hitOffset = off;
              break;
            }
          }
        }
        if (hitOffset !== null) break;
      }
      if (hitOffset !== null) devs.push(hitOffset);
    }

    if (devs.length >= 6) {
      let minD = Infinity;
      let maxD = -Infinity;
      for (const v of devs) {
        if (v < minD) minD = v;
        if (v > maxD) maxD = v;
      }
      const span = maxD - minD;
      if (span > maxResidual) maxResidual = span;
    }
  }
  return Number(Math.min(99.9, maxResidual).toFixed(2));
}

function measureMaskFeatures(m, rw, rh) {
  let perim = 0;
  let bx0 = rw, by0 = rh, bx1 = -1, by1 = -1;
  for (let y = 1; y < rh - 1; y++) {
    const rowOff = y * rw;
    for (let x = 1; x < rw - 1; x++) {
      const p = rowOff + x;
      if (m[p]) {
        if (x < bx0) bx0 = x;
        if (x > bx1) bx1 = x;
        if (y < by0) by0 = y;
        if (y > by1) by1 = y;
        if (!m[p - 1] || !m[p + 1] || !m[p - rw] || !m[p + rw]) {
          perim++;
        }
      }
    }
  }
  const bw = bx1 >= bx0 ? bx1 - bx0 + 1 : 0;
  const bh = by1 >= by0 ? by1 - by0 + 1 : 0;
  const aspect = bw > 0 && bh > 0 ? Math.max(bw, bh) / Math.min(bw, bh) : 0;
  return { perim, bw, bh, aspect };
}

function mapPointFromTpl(px, py, tplCx, tplCy, srcCx, srcCy, rotRad) {
  const dx = px - tplCx;
  const dy = py - tplCy;
  const c = Math.cos(rotRad);
  const s = Math.sin(rotRad);
  return [srcCx + dx * c - dy * s, srcCy + dx * s + dy * c];
}

export function evaluateFrame({
  srcCtx,
  outCtx,
  roi,
  tol,
  preset,
  lightBias,
  useLightComp,
  showEdges,
  showSegs,
  uploadedImage,
  webcamActive,
  videoEl,
  templateState,
  dragBox,
  viewMode = "overlay",
  highlightDefectIdx = -1,
  usePoseAlign = true,
}) {
  const t0 = performance.now();
  renderSceneToSource(srcCtx, { preset, lightBias, uploadedImage, webcamActive, videoEl, roi, fastEval: !outCtx });
  const t1 = performance.now();

  const rw = roi.w;
  const rh = roi.h;
  const DIV = (rw >= 120 && rh >= 120) ? 2 : 1;
  const sw = Math.floor(rw / DIV);
  const sh = Math.floor(rh / DIV);
  const pool = getRoiPool(sw, sh);
  const gray = pool.gray;
  const norm = pool.norm;
  const mask = pool.mask;
  const roiFrame = srcCtx.getImageData(roi.x, roi.y, rw, rh);
  const t2 = performance.now();
  const data = roiFrame.data;

  let minG = 255;
  let maxG = 0;
  const nPix = sw * sh;
  for (let y = 0; y < sh; y++) {
    const rowPixOff = y * sw;
    const srcRowOff = (y * DIV) * rw;
    for (let x = 0; x < sw; x++) {
      const idx = (srcRowOff + x * DIV) << 2;
      const g = (data[idx] * 77 + data[idx + 1] * 150 + data[idx + 2] * 29) >> 8;
      gray[rowPixOff + x] = g;
      if (g < minG) minG = g;
      if (g > maxG) maxG = g;
    }
  }

  let thresh = 128;
  if (useLightComp) {
    const span = Math.max(16, maxG - minG);
    const invSpan255 = 255.0 / span;
    let normSum = 0;
    for (let i = 0; i < nPix; i++) {
      let v = ((gray[i] - minG) * invSpan255 + 0.5) | 0;
      if (v < 0) v = 0;
      else if (v > 255) v = 255;
      norm[i] = v;
      normSum += v;
    }
    thresh = Math.max(40, Math.min(210, normSum / nPix - 24));
  } else {
    norm.set(gray);
    thresh = 128;
  }

  const histRaw = pool.histRaw;
  histRaw.fill(0);
  let histMax = 1;
  for (let i = 0; i < nPix; i++) {
    const b = norm[i] >> 2;
    const c = ++histRaw[b];
    if (c > histMax) histMax = c;
  }
  const hist = Array.from(histRaw, (v) => v / histMax);

  mask.fill(0);
  let rawArea = 0;
  let sumX = 0;
  let sumY = 0;
  let bx0 = sw, by0 = sh, bx1 = -1, by1 = -1;

  for (let y = 0; y < sh; y++) {
    const rowOff = y * sw;
    for (let x = 0; x < sw; x++) {
      if (norm[rowOff + x] < thresh) {
        mask[rowOff + x] = 1;
        rawArea++;
        sumX += x;
        sumY += y;
        if (x < bx0) bx0 = x;
        if (x > bx1) bx1 = x;
        if (y < by0) by0 = y;
        if (y > by1) by1 = y;
      }
    }
  }

  const area = rawArea * DIV * DIV;
  const wantEdgePts = Boolean(outCtx && showEdges && viewMode === "overlay");
  const edgePoints = wantEdgePts ? [] : null;
  let rawPerim = 0;
  const eyStart = Math.max(1, by0);
  const eyEnd = Math.min(sh - 1, by1 + 1);
  const exStart = Math.max(1, bx0);
  const exEnd = Math.min(sw - 1, bx1 + 1);
  if (wantEdgePts) {
    for (let y = 1; y < sh - 1; y++) {
      const rowOff = y * sw;
      for (let x = 1; x < sw - 1; x++) {
        const p = rowOff + x;
        if (mask[p]) {
          if (!mask[p - 1] || !mask[p + 1] || !mask[p - sw] || !mask[p + sw]) {
            rawPerim++;
            edgePoints.push(roi.x + x * DIV, roi.y + y * DIV);
          }
        } else {
          const gx = norm[p + 1] - norm[p - 1];
          const gy = norm[p + sw] - norm[p - sw];
          if ((gx < 0 ? -gx : gx) + (gy < 0 ? -gy : gy) > 68) {
            edgePoints.push(roi.x + x * DIV, roi.y + y * DIV);
          }
        }
      }
    }
  } else if (rawArea > 0) {
    for (let y = eyStart; y < eyEnd; y++) {
      const rowOff = y * sw;
      for (let x = exStart; x < exEnd; x++) {
        const p = rowOff + x;
        if (mask[p] && (!mask[p - 1] || !mask[p + 1] || !mask[p - sw] || !mask[p + sw])) {
          rawPerim++;
        }
      }
    }
  }

  const bwS = bx1 >= bx0 ? bx1 - bx0 + 1 : 0;
  const bhS = by1 >= by0 ? by1 - by0 + 1 : 0;
  const bw = bwS * DIV;
  const bh = bhS * DIV;
  const moments = computeMaskMoments(mask, sw, sh, rawArea, sumX, sumY, bx0, by0, bx1, by1);
  const cxFull = moments.cx * DIV;
  const cyFull = moments.cy * DIV;

  let activeTpl = templateState && templateState.mask ? templateState : null;
  let evalMask = mask;
  let alignUsed = false;
  let alignRad = 0;

  if (activeTpl && activeTpl.mask.length === mask.length && area > 2000 && usePoseAlign && activeTpl.cx !== undefined) {
    const tplCxS = activeTpl.cx / DIV;
    const tplCyS = activeTpl.cy / DIV;
    const dRad = normalizeRad(moments.angleRad - (activeTpl.angleRad || 0));
    const needRot = moments.orientedAspect >= 1.08 && Math.abs(dRad) >= (2 * Math.PI) / 180;
    const needShift = Math.hypot(moments.cx - tplCxS, moments.cy - tplCyS) >= (2.0 / DIV);

    if (needShift || needRot) {
      const cw = sw >> 1;
      const ch = sh >> 1;
      const cCur = downsampleMask2x2(mask, sw, sh, pool.coarseCur);
      if (!activeTpl._coarse || activeTpl._coarse.length !== cw * ch) {
        activeTpl._coarse = downsampleMask2x2(activeTpl.mask, sw, sh, new Uint8Array(cw * ch));
      }
      const cTpl = activeTpl._coarse;
      let bestCoarseDiff = countMaskDiff(cCur, cTpl);
      let candAlign = false;
      let candRad = 0;

      if (needShift || needRot) {
        warpMaskToTemplate(cCur, cw, ch, moments.cx * 0.5, moments.cy * 0.5, tplCxS * 0.5, tplCyS * 0.5, 0, pool.coarseTmp);
        const shiftDiff = countMaskDiff(pool.coarseTmp, cTpl);
        if (shiftDiff < bestCoarseDiff * 0.85) {
          candAlign = true;
          candRad = 0;
          bestCoarseDiff = shiftDiff;
        }
      }
      if (needRot) {
        warpMaskToTemplate(cCur, cw, ch, moments.cx * 0.5, moments.cy * 0.5, tplCxS * 0.5, tplCyS * 0.5, dRad, pool.coarseTmp);
        const d1 = countMaskDiff(pool.coarseTmp, cTpl);
        warpMaskToTemplate(cCur, cw, ch, moments.cx * 0.5, moments.cy * 0.5, tplCxS * 0.5, tplCyS * 0.5, dRad + Math.PI, pool.coarseTmp);
        const d2 = countMaskDiff(pool.coarseTmp, cTpl);
        const rDiff = d2 < d1 ? d2 : d1;
        const rRad = d2 < d1 ? dRad + Math.PI : dRad;
        if (rDiff < bestCoarseDiff * 0.85) {
          candAlign = true;
          candRad = rRad;
          bestCoarseDiff = rDiff;
        }
      }

      if (candAlign) {
        evalMask = warpMaskToTemplate(mask, sw, sh, moments.cx, moments.cy, tplCxS, tplCyS, candRad, pool.warped);
        alignUsed = true;
        alignRad = candRad;
      }
    }
  }

  let evalPerim = rawPerim * DIV;
  let aspect = bwS > 0 && bhS > 0 ? Math.max(bwS, bhS) / Math.min(bwS, bhS) : 0;
  if (alignUsed) {
    const mf = measureMaskFeatures(evalMask, sw, sh);
    if (mf.perim > 0) evalPerim = mf.perim * DIV;
    if (mf.aspect > 0) aspect = mf.aspect;
  }
  const circularity = evalPerim > 0 ? Math.min(1.0, (4 * Math.PI * area) / (evalPerim * evalPerim)) : 0;
  const segBounds = !alignUsed && rawArea > 0 ? { bx0, by0, bx1, by1 } : null;
  const alignedSegments = extractStraightSegments(evalMask, sw, sh, segBounds, DIV);
  const straightness = Number((computeMaskStraightnessPx(evalMask, sw, sh, alignedSegments, DIV) * DIV).toFixed(2));
  const segments = alignUsed && activeTpl
    ? alignedSegments.map((s) => {
        const [x1, y1] = mapPointFromTpl(s.x1, s.y1, activeTpl.cx / DIV, activeTpl.cy / DIV, moments.cx, moments.cy, alignRad);
        const [x2, y2] = mapPointFromTpl(s.x2, s.y2, activeTpl.cx / DIV, activeTpl.cy / DIV, moments.cx, moments.cy, alignRad);
        return { x1: x1 * DIV, y1: y1 * DIV, x2: x2 * DIV, y2: y2 * DIV };
      })
    : alignedSegments.map((s) => ({ x1: s.x1 * DIV, y1: s.y1 * DIV, x2: s.x2 * DIV, y2: s.y2 * DIV }));

  if (!activeTpl && area > 3200) {
    activeTpl = {
      mask: new Uint8Array(mask),
      area,
      perim: evalPerim,
      circularity,
      aspect,
      segCnt: alignedSegments.length,
      cx: cxFull,
      cy: cyFull,
      angleRad: moments.angleRad,
      angleDeg: (moments.angleRad * 180) / Math.PI,
    };
  }

  const defectRects = [];
  if (activeTpl && activeTpl.mask.length === evalMask.length && area > 2000) {
    const diffThresh = Number(tol?.diffThresh ?? 65);
    const cellDiffRatio = Math.max(0.18, Math.min(0.75, 0.42 * (diffThresh / 65)));
    const minDefectCells = diffThresh <= 45 ? 2 : diffThresh >= 95 ? 6 : 4;
    const cell = Math.max(6, Math.round(24 / DIV));
    const cols = Math.floor(sw / cell);
    const rows = Math.floor(sh / cell);
    const diffGrid = new Uint8Array(cols * rows);
    for (let cy = 0; cy < rows; cy++) {
      for (let cx = 0; cx < cols; cx++) {
        let diffPix = 0;
        for (let dy = 0; dy < cell; dy++) {
          const off = (cy * cell + dy) * sw + cx * cell;
          for (let dx = 0; dx < cell; dx++) {
            if (evalMask[off + dx] !== activeTpl.mask[off + dx]) diffPix++;
          }
        }
        if (diffPix > cell * cell * cellDiffRatio) diffGrid[cy * cols + cx] = 1;
      }
    }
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
          for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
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
        if (count >= minDefectCells) {
          const rx0 = gx0 * cell;
          const ry0 = gy0 * cell;
          const rbw = (gx1 - gx0 + 1) * cell;
          const rbh = (gy1 - gy0 + 1) * cell;
          if (alignUsed) {
            const tplCxS = activeTpl.cx / DIV;
            const tplCyS = activeTpl.cy / DIV;
            const pts = [
              mapPointFromTpl(rx0, ry0, tplCxS, tplCyS, moments.cx, moments.cy, alignRad),
              mapPointFromTpl(rx0 + rbw, ry0, tplCxS, tplCyS, moments.cx, moments.cy, alignRad),
              mapPointFromTpl(rx0, ry0 + rbh, tplCxS, tplCyS, moments.cx, moments.cy, alignRad),
              mapPointFromTpl(rx0 + rbw, ry0 + rbh, tplCxS, tplCyS, moments.cx, moments.cy, alignRad),
            ];
            const mx0 = Math.max(0, Math.round(Math.min(...pts.map((p) => p[0])) * DIV));
            const my0 = Math.max(0, Math.round(Math.min(...pts.map((p) => p[1])) * DIV));
            const mx1 = Math.min(rw, Math.round(Math.max(...pts.map((p) => p[0])) * DIV));
            const my1 = Math.min(rh, Math.round(Math.max(...pts.map((p) => p[1])) * DIV));
            defectRects.push([roi.x + mx0, roi.y + my0, Math.max(12, mx1 - mx0), Math.max(12, my1 - my0)]);
          } else {
            defectRects.push([roi.x + rx0 * DIV, roi.y + ry0 * DIV, rbw * DIV, rbh * DIV]);
          }
        }
      }
    }
  }

  let isOk = true;
  let reason = "PASS";
  if (area < 3200) {
    isOk = false;
    reason = "NO_PART";
  } else if (defectRects.length > 0 && preset !== "oversize" && preset !== "skew" && preset !== "broken_edge") {
    isOk = false;
    reason = "DEFECT_LOC";
  } else if (activeTpl) {
    if (Math.abs(area - activeTpl.area) / activeTpl.area > tol.areaRatio) {
      isOk = false;
      reason = "AREA_NG";
    } else if (Math.abs(evalPerim - activeTpl.perim) / Math.max(1, activeTpl.perim) > tol.perimRatio) {
      isOk = false;
      reason = "PERIM_NG";
    } else if (Math.abs(circularity - activeTpl.circularity) > tol.circDiff) {
      isOk = false;
      reason = "CIRC_NG";
    } else if (Math.abs(aspect - activeTpl.aspect) > tol.aspectDiff) {
      isOk = false;
      reason = "ASPECT_NG";
    } else if (Math.abs(segments.length - activeTpl.segCnt) > tol.segDiff) {
      isOk = false;
      reason = "EDGE_NG";
    } else if (straightness > (tol.straightnessPx ?? 18.0)) {
      isOk = false;
      reason = "STRAIGHT_NG";
    } else if (defectRects.length > 0) {
      isOk = false;
      reason = "DEFECT_LOC";
    }
  }

  const cycleMs = Math.max(0.4, performance.now() - t0);
  const perf = {
    renderMs: Number((t1 - t0).toFixed(1)),
    getImgMs: Number((t2 - t1).toFixed(1)),
    jsMs: Number((performance.now() - t2).toFixed(1)),
    totalMs: Number(cycleMs.toFixed(1)),
  };
  if (typeof window !== "undefined") {
    window.__visionPerf = perf;
  }
  const throughput = 1000 / cycleMs;
  let viz3d = null;

  if (outCtx) {
    viz3d = buildViz3dGrid(norm, mask, evalMask, activeTpl?.mask || null, sw, sh);
    if (viewMode === "binary" || viewMode === "diff") {
      // 生成二值掩膜图或模板差分高亮图，用于直观展示底层视觉处理过程
      const visImg = outCtx.createImageData(WORK_W, WORK_H);
      const vd = visImg.data;
      for (let i = 0; i < vd.length; i += 4) {
        vd[i] = 16; vd[i + 1] = 19; vd[i + 2] = 24; vd[i + 3] = 255;
      }
      for (let y = 0; y < rh; y++) {
        const sy = Math.min(sh - 1, Math.floor(y / DIV));
        for (let x = 0; x < rw; x++) {
          const sx = Math.min(sw - 1, Math.floor(x / DIV));
          const p = sy * sw + sx;
          const outIdx = ((roi.y + y) * WORK_W + (roi.x + x)) * 4;
          if (viewMode === "binary") {
            const val = mask[p] ? 235 : 22;
            vd[outIdx] = val;
            vd[outIdx + 1] = mask[p] ? 242 : 26;
            vd[outIdx + 2] = mask[p] ? 250 : 34;
          } else {
            const isDiff = activeTpl && activeTpl.mask.length === evalMask.length && evalMask[p] !== activeTpl.mask[p];
            if (isDiff) {
              vd[outIdx] = 239; vd[outIdx + 1] = 68; vd[outIdx + 2] = 68;
            } else if (evalMask[p]) {
              vd[outIdx] = 48; vd[outIdx + 1] = 64; vd[outIdx + 2] = 88;
            }
          }
        }
      }
      outCtx.putImageData(visImg, 0, 0);
    } else {
      outCtx.drawImage(srcCtx.canvas, 0, 0);
    }
    if (showEdges && viewMode === "overlay" && edgePoints) {
      outCtx.fillStyle = "rgba(43, 180, 220, 0.85)";
      for (let i = 0; i < edgePoints.length; i += 2) {
        outCtx.fillRect(edgePoints[i], edgePoints[i + 1], 3, 3);
      }
    }
    drawCornerRoi(outCtx, roi.x, roi.y, roi.w, roi.h, useLightComp ? "#2b7de9" : "#8b93a6");

    if (bw > 0) {
      outCtx.strokeStyle = isOk ? "#2ea043" : "#da3633";
      outCtx.lineWidth = 4;
      outCtx.strokeRect(roi.x + bx0 * DIV, roi.y + by0 * DIV, bw, bh);
      const mcx = roi.x + cxFull;
      const mcy = roi.y + cyFull;
      outCtx.strokeStyle = "#d29922";
      outCtx.lineWidth = 3;
      outCtx.beginPath();
      outCtx.moveTo(mcx - 14, mcy); outCtx.lineTo(mcx + 14, mcy);
      outCtx.moveTo(mcx, mcy - 14); outCtx.lineTo(mcx, mcy + 14);
      outCtx.stroke();
    }

    if (showSegs) {
      outCtx.strokeStyle = "#39c5bb";
      outCtx.lineWidth = 4;
      for (const s of segments) {
        outCtx.beginPath();
        outCtx.moveTo(roi.x + s.x1, roi.y + s.y1);
        outCtx.lineTo(roi.x + s.x2, roi.y + s.y2);
        outCtx.stroke();
      }
    }

    for (let idx = 0; idx < defectRects.length; idx++) {
      const [dx, dy, dw, dh] = defectRects[idx];
      const isActive = idx === highlightDefectIdx;
      if (isActive) {
        outCtx.strokeStyle = "#f59e0b";
        outCtx.lineWidth = 8;
        outCtx.strokeRect(dx - 4, dy - 4, dw + 8, dh + 8);
      }
      outCtx.strokeStyle = isActive ? "#f59e0b" : "#da3633";
      outCtx.lineWidth = isActive ? 4 : 3.5;
      outCtx.strokeRect(dx, dy, dw, dh);
      outCtx.fillStyle = isActive ? "rgba(245, 158, 11, 0.28)" : "rgba(218, 54, 51, 0.20)";
      outCtx.fillRect(dx, dy, dw, dh);
      outCtx.fillStyle = isActive ? "#d97706" : "#da3633";
      outCtx.fillRect(dx, Math.max(6, dy - 30), 134, 26);
      outCtx.fillStyle = "#ffffff";
      outCtx.font = "bold 15px Microsoft YaHei, sans-serif";
      outCtx.fillText(`#${idx + 1} 缺料/缺陷`, dx + 8, Math.max(24, dy - 11));
    }

    if (dragBox) {
      outCtx.strokeStyle = "#d29922";
      outCtx.lineWidth = 3;
      outCtx.setLineDash([10, 6]);
      outCtx.strokeRect(dragBox.x, dragBox.y, dragBox.w, dragBox.h);
      outCtx.setLineDash([]);
    }

    // 简洁工程角标 HUD（浅色磨砂底，无黑边暗角）
    outCtx.fillStyle = "rgba(255, 255, 255, 0.88)";
    outCtx.fillRect(16, 14, 246, 32);
    outCtx.strokeStyle = "rgba(148, 163, 184, 0.55)";
    outCtx.lineWidth = 1.5;
    outCtx.strokeRect(16, 14, 246, 32);
    outCtx.fillStyle = "#1e293b";
    outCtx.font = "600 16px 'Microsoft YaHei UI', sans-serif";
    outCtx.fillText("GC2093 · 1280×960", 28, 36);

    outCtx.fillStyle = isOk ? "rgba(22, 163, 74, 0.92)" : "rgba(220, 38, 38, 0.92)";
    outCtx.fillRect(1002, 14, 262, 32);
    outCtx.fillStyle = "#ffffff";
    outCtx.font = "bold 17px 'Segoe UI', Consolas, sans-serif";
    outCtx.fillText(`${isOk ? "OK" : "NG"} [${reason}]`, 1018, 36);
  }

  const poseDx = alignUsed && activeTpl && activeTpl.cx !== undefined ? Math.round(cxFull - activeTpl.cx) : 0;
  const poseDy = alignUsed && activeTpl && activeTpl.cy !== undefined ? Math.round(cyFull - activeTpl.cy) : 0;
  const poseDeg = alignUsed && alignRad !== 0 && activeTpl && activeTpl.angleRad !== undefined
    ? Number(((normalizeRad(moments.angleRad - activeTpl.angleRad) * 180) / Math.PI).toFixed(1))
    : 0;

  return {
    status: isOk ? "OK" : "NG",
    reason,
    area,
    perim: evalPerim,
    circularity,
    aspect,
    seg_cnt: segments.length,
    straightness,
    defects: defectRects.length,
    defectRects,
    cycle_ms: cycleMs,
    throughput,
    mask,
    cx: cxFull,
    cy: cyFull,
    angleRad: moments.angleRad,
    angleDeg: (moments.angleRad * 180) / Math.PI,
    poseDx,
    poseDy,
    poseDeg,
    aligned: alignUsed,
    bboxW: bw,
    bboxH: bh,
    hist,
    thresh: Math.round(thresh),
    resolvedTemplate: activeTpl,
    viz3d,
    perf,
  };
}

function buildViz3dGrid(norm, partMask, evalMask, tplMask, rw, rh, gw = 64, gh = 48) {
  if (!norm || !partMask || rw < 8 || rh < 8) return null;
  let fgSum = 0;
  let fgCnt = 0;
  for (let i = 0; i < rw * rh; i++) {
    if (partMask[i]) {
      fgSum += norm[i];
      fgCnt++;
    }
  }
  const fgMean = fgCnt > 0 ? fgSum / fgCnt : 128;
  let varSum = 0;
  for (let i = 0; i < rw * rh; i++) {
    if (partMask[i]) {
      const d = norm[i] - fgMean;
      varSum += d * d;
    }
  }
  const fgStd = fgCnt > 0 ? Math.sqrt(varSum / fgCnt) : 24;
  const denom = Math.max(fgStd * 2.4, 28);

  const grayGrid = new Float32Array(gw * gh);
  const energyGrid = new Float32Array(gw * gh);
  const partMaskGrid = new Uint8Array(gw * gh);
  const tplMaskGrid = tplMask ? new Uint8Array(gw * gh) : null;
  const missingMaskGrid = tplMask ? new Uint8Array(gw * gh) : null;
  let maxEnergy = 0;

  for (let gy = 0; gy < gh; gy++) {
    const y0 = Math.floor((gy * rh) / gh);
    const y1 = Math.max(y0 + 1, Math.floor(((gy + 1) * rh) / gh));
    for (let gx = 0; gx < gw; gx++) {
      const x0 = Math.floor((gx * rw) / gw);
      const x1 = Math.max(x0 + 1, Math.floor(((gx + 1) * rw) / gw));
      let gSum = 0;
      let eSum = 0;
      let eMax = 0;
      let pCnt = 0;
      let evCnt = 0;
      let tpCnt = 0;
      let diffCnt = 0;
      let total = 0;

      for (let py = y0; py < y1; py++) {
        const rowOff = py * rw;
        for (let px = x0; px < x1; px++) {
          const idx = rowOff + px;
          total++;
          const gVal = norm[idx] / 255;
          gSum += gVal;
          const isPart = partMask[idx] ? 1 : 0;
          const isEval = evalMask && evalMask[idx] ? 1 : 0;
          pCnt += isPart;
          evCnt += isEval;
          let isTpl = 0;
          let isDiff = 0;
          if (tplMask) {
            isTpl = tplMask[idx] ? 1 : 0;
            tpCnt += isTpl;
            isDiff = isEval !== isTpl ? 1 : 0;
            diffCnt += isDiff;
          }
          const dev = isPart ? Math.min(1, Math.abs(norm[idx] - fgMean) / denom) : 0;
          const cellE = Math.min(1, isDiff * 0.72 + dev * 0.65);
          eSum += cellE;
          if (cellE > eMax) eMax = cellE;
        }
      }

      const o = gy * gw + gx;
      const meanG = total > 0 ? gSum / total : 0;
      const meanE = total > 0 ? eSum / total : 0;
      const blendedE = Math.min(1, 0.55 * meanE + 0.45 * eMax);
      grayGrid[o] = Number(meanG.toFixed(3));
      energyGrid[o] = Number(blendedE.toFixed(3));
      if (blendedE > maxEnergy) maxEnergy = blendedE;
      partMaskGrid[o] = pCnt * 2 >= total ? 1 : 0;
      if (tplMaskGrid && missingMaskGrid) {
        const hasTpl = tpCnt * 2 >= total ? 1 : 0;
        const hasEval = evCnt * 2 >= total ? 1 : 0;
        tplMaskGrid[o] = hasTpl;
        missingMaskGrid[o] = (hasTpl && !hasEval) || diffCnt * 3 >= total ? 1 : 0;
      }
    }
  }

  return {
    gw,
    gh,
    grayGrid: Array.from(grayGrid),
    energyGrid: Array.from(energyGrid),
    partMaskGrid: Array.from(partMaskGrid),
    tplMaskGrid: tplMaskGrid ? Array.from(tplMaskGrid) : null,
    missingMaskGrid: missingMaskGrid ? Array.from(missingMaskGrid) : null,
    maxEnergy: Number(maxEnergy.toFixed(3)),
    source: "live_roi",
  };
}

export function extractViz3dFromImageElement(imgEl, gw = 64, gh = 48) {
  if (!imgEl) return null;
  const cw = Math.min(320, Math.max(64, imgEl.naturalWidth || imgEl.width || 320));
  const ch = Math.min(240, Math.max(48, imgEl.naturalHeight || imgEl.height || 240));
  const canvas = document.createElement("canvas");
  canvas.width = cw;
  canvas.height = ch;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(imgEl, 0, 0, cw, ch);
  const imgData = ctx.getImageData(0, 0, cw, ch).data;

  const gray = new Float32Array(cw * ch);
  const redBoost = new Float32Array(cw * ch);
  let borderSum = 0;
  let borderCnt = 0;
  for (let y = 0; y < ch; y++) {
    for (let x = 0; x < cw; x++) {
      const i = y * cw + x;
      const p = i * 4;
      const r = imgData[p];
      const g = imgData[p + 1];
      const b = imgData[p + 2];
      const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
      gray[i] = lum;
      // Red/orange HUD defect markers or bright rust stand out in R - B
      redBoost[i] = Math.max(0, Math.min(1, (r - Math.max(g, b) * 0.85) / 140));
      if (x < 6 || x >= cw - 6 || y < 6 || y >= ch - 6) {
        borderSum += lum;
        borderCnt++;
      }
    }
  }
  const bgLum = borderCnt > 0 ? borderSum / borderCnt : 0.85;
  const partMask = new Uint8Array(cw * ch);
  let fgSum = 0;
  let fgCnt = 0;
  for (let i = 0; i < cw * ch; i++) {
    if (Math.abs(gray[i] - bgLum) > 0.14) {
      partMask[i] = 1;
      fgSum += gray[i];
      fgCnt++;
    }
  }
  const fgMean = fgCnt > 0 ? fgSum / fgCnt : bgLum;

  const grayGrid = new Array(gw * gh);
  const energyGrid = new Array(gw * gh);
  const partMaskGrid = new Array(gw * gh);
  let maxEnergy = 0;

  for (let gy = 0; gy < gh; gy++) {
    const y0 = Math.floor((gy * ch) / gh);
    const y1 = Math.max(y0 + 1, Math.floor(((gy + 1) * ch) / gh));
    for (let gx = 0; gx < gw; gx++) {
      const x0 = Math.floor((gx * cw) / gw);
      const x1 = Math.max(x0 + 1, Math.floor(((gx + 1) * cw) / gw));
      let gSum = 0;
      let eMax = 0;
      let eSum = 0;
      let pCnt = 0;
      let total = 0;
      for (let py = y0; py < y1; py++) {
        for (let px = x0; px < x1; px++) {
          const idx = py * cw + px;
          total++;
          gSum += gray[idx];
          pCnt += partMask[idx];
          const dev = partMask[idx] ? Math.min(1, Math.abs(gray[idx] - fgMean) * 2.6) : 0;
          const cellE = Math.min(1, Math.max(dev * 0.85, redBoost[idx] * 0.95));
          eSum += cellE;
          if (cellE > eMax) eMax = cellE;
        }
      }
      const o = gy * gw + gx;
      const eVal = Math.min(1, 0.55 * (eSum / total) + 0.45 * eMax);
      grayGrid[o] = Number((gSum / total).toFixed(3));
      energyGrid[o] = Number(eVal.toFixed(3));
      if (eVal > maxEnergy) maxEnergy = eVal;
      partMaskGrid[o] = pCnt * 2 >= total ? 1 : 0;
    }
  }

  return {
    gw,
    gh,
    grayGrid,
    energyGrid,
    partMaskGrid,
    tplMaskGrid: null,
    missingMaskGrid: null,
    maxEnergy: Number(maxEnergy.toFixed(3)),
    source: "archive_reconstruct",
  };
}
