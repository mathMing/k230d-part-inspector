export const WORK_W = 1280;
export const WORK_H = 960;

export function createDefaultRoi() {
  return { x: 220, y: 156, w: 840, h: 648 };
}

export function extractStraightSegments(mask, rw, rh) {
  const segs = [];
  const MIN_LEN = 96;
  const MAX_GAP = 3;

  for (let y = 3; y < rh - 3; y++) {
    let topStart = -1, topEnd = -1, topGap = 0;
    let botStart = -1, botEnd = -1, botGap = 0;
    for (let x = 2; x < rw - 2; x++) {
      const p = y * rw + x;
      const isTop =
        (mask[p - rw] && !mask[p - 2 * rw]) ||
        (mask[p] && !mask[p - rw]) ||
        (mask[p + rw] && !mask[p]);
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
        (mask[p - rw] && !mask[p]) ||
        (mask[p] && !mask[p + rw]) ||
        (mask[p + rw] && !mask[p + 2 * rw]);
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

  for (let x = 3; x < rw - 3; x++) {
    let leftStart = -1, leftEnd = -1, leftGap = 0;
    let rightStart = -1, rightEnd = -1, rightGap = 0;
    for (let y = 2; y < rh - 2; y++) {
      const p = y * rw + x;
      const isLeft =
        (mask[p - 1] && !mask[p - 2]) ||
        (mask[p] && !mask[p - 1]) ||
        (mask[p + 1] && !mask[p]);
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
        (mask[p - 1] && !mask[p]) ||
        (mask[p] && !mask[p + 1]) ||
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
            ? Math.abs(a.y1 - b.y1) <= 16 && Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1) >= -16
            : Math.abs(a.x1 - b.x1) <= 16 && Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1) >= -16;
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

export function renderSceneToSource(srcCtx, { preset, lightBias, uploadedImage, webcamActive, videoEl, roi }) {
  if (webcamActive && videoEl && videoEl.readyState >= 2) {
    srcCtx.drawImage(videoEl, 0, 0, WORK_W, WORK_H);
    return;
  }
  if (uploadedImage) {
    srcCtx.fillStyle = "#d9e1ec";
    srcCtx.fillRect(0, 0, WORK_W, WORK_H);
    const scale = Math.min((roi.w - 80) / uploadedImage.width, (roi.h - 80) / uploadedImage.height);
    const dw = uploadedImage.width * scale;
    const dh = uploadedImage.height * scale;
    srcCtx.drawImage(uploadedImage, (WORK_W - dw) / 2, (WORK_H - dh) / 2, dw, dh);
    return;
  }

  const bgVal = Math.max(46, Math.min(248, 216 + lightBias));
  const rad = srcCtx.createRadialGradient(WORK_W * 0.5, WORK_H * 0.48, 140, WORK_W * 0.5, WORK_H * 0.5, WORK_W * 0.72);
  rad.addColorStop(0, `rgb(${Math.min(255, bgVal + 10)}, ${Math.min(255, bgVal + 13)}, ${Math.min(255, bgVal + 18)})`);
  rad.addColorStop(0.7, `rgb(${bgVal}, ${Math.min(255, bgVal + 3)}, ${Math.min(255, bgVal + 8)})`);
  rad.addColorStop(1, `rgb(${Math.max(28, bgVal - 34)}, ${Math.max(30, bgVal - 30)}, ${Math.max(34, bgVal - 24)})`);
  srcCtx.fillStyle = rad;
  srcCtx.fillRect(0, 0, WORK_W, WORK_H);

  // 背光台微纹理（不影响二值化分割）
  srcCtx.strokeStyle = "rgba(15, 23, 42, 0.035)";
  srcCtx.lineWidth = 1;
  for (let gx = 0; gx <= WORK_W; gx += 64) {
    srcCtx.beginPath();
    srcCtx.moveTo(gx, 0);
    srcCtx.lineTo(gx, WORK_H);
    srcCtx.stroke();
  }
  for (let gy = 0; gy <= WORK_H; gy += 64) {
    srcCtx.beginPath();
    srcCtx.moveTo(0, gy);
    srcCtx.lineTo(WORK_W, gy);
    srcCtx.stroke();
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

  // 零件微投影（保持高亮度避免误判为前景）
  srcCtx.save();
  srcCtx.shadowColor = "rgba(15, 23, 42, 0.14)";
  srcCtx.shadowBlur = 12;
  srcCtx.shadowOffsetX = 4;
  srcCtx.shadowOffsetY = 6;
  tracePartPath();
  srcCtx.fillStyle = `rgb(${partVal}, ${partVal + 5}, ${partVal + 12})`;
  srcCtx.fill();
  srcCtx.restore();

  // 金属拉丝质感与倒角高光
  srcCtx.save();
  tracePartPath();
  srcCtx.clip();
  const metalGrad = srcCtx.createLinearGradient(x0, y0, x0 + pw, y0 + ph);
  metalGrad.addColorStop(0, `rgb(${partVal + 14}, ${partVal + 19}, ${partVal + 28})`);
  metalGrad.addColorStop(0.45, `rgb(${partVal}, ${partVal + 5}, ${partVal + 12})`);
  metalGrad.addColorStop(1, `rgb(${Math.max(8, partVal - 10)}, ${Math.max(10, partVal - 5)}, ${partVal + 2})`);
  srcCtx.fillStyle = metalGrad;
  srcCtx.fillRect(x0 - 4, y0 - 4, pw + 8, ph + 8);

  // 拉丝纹理细纹
  for (let sy = y0; sy < y0 + ph; sy += 4) {
    srcCtx.fillStyle = sy % 8 === 0 ? "rgba(255, 255, 255, 0.035)" : "rgba(0, 0, 0, 0.04)";
    srcCtx.fillRect(x0, sy, pw, 1);
  }

  // 外缘倒角高光
  tracePartPath();
  srcCtx.strokeStyle = "rgba(226, 232, 240, 0.22)";
  srcCtx.lineWidth = 3;
  srcCtx.stroke();
  srcCtx.restore();

  // 中心通孔与内倒角
  srcCtx.save();
  srcCtx.fillStyle = `rgb(${bgVal}, ${Math.min(255, bgVal + 3)}, ${Math.min(255, bgVal + 8)})`;
  srcCtx.beginPath();
  srcCtx.arc(cx, cy, boreR, 0, Math.PI * 2);
  srcCtx.fill();
  srcCtx.strokeStyle = `rgba(${Math.min(255, partVal + 70)}, ${Math.min(255, partVal + 76)}, ${Math.min(255, partVal + 88)}, 0.45)`;
  srcCtx.lineWidth = 3;
  srcCtx.beginPath();
  srcCtx.arc(cx, cy, boreR + 1.5, 0, Math.PI * 2);
  srcCtx.stroke();
  srcCtx.restore();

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

function computeMaskMoments(mask, rw, rh, area, sumX, sumY) {
  if (area <= 0) {
    return { cx: rw * 0.5, cy: rh * 0.5, angleRad: 0, orientedAspect: 1 };
  }
  const cx = sumX / area;
  const cy = sumY / area;
  let mu20 = 0;
  let mu02 = 0;
  let mu11 = 0;
  for (let y = 0; y < rh; y++) {
    const dy = y - cy;
    const rowOff = y * rw;
    for (let x = 0; x < rw; x++) {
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
  for (let y = 0; y < rh; y++) {
    const dy = y - cy;
    const rowOff = y * rw;
    for (let x = 0; x < rw; x++) {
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

function warpMaskToTemplate(srcMask, rw, rh, srcCx, srcCy, dstCx, dstCy, rotRad) {
  const out = new Uint8Array(rw * rh);
  const c = Math.cos(rotRad);
  const s = Math.sin(rotRad);
  for (let y = 0; y < rh; y++) {
    const dy = y - dstCy;
    const rowOff = y * rw;
    for (let x = 0; x < rw; x++) {
      const dx = x - dstCx;
      const sx = Math.round(srcCx + dx * c - dy * s);
      const sy = Math.round(srcCy + dx * s + dy * c);
      if (sx >= 0 && sx < rw && sy >= 0 && sy < rh) {
        out[rowOff + x] = srcMask[sy * rw + sx];
      }
    }
  }
  return out;
}

function countMaskDiff(a, b) {
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) diff++;
  }
  return diff;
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
  renderSceneToSource(srcCtx, { preset, lightBias, uploadedImage, webcamActive, videoEl, roi });

  const frame = srcCtx.getImageData(0, 0, WORK_W, WORK_H);
  const data = frame.data;
  const rw = roi.w;
  const rh = roi.h;
  const gray = new Uint8Array(rw * rh);

  let minG = 255;
  let maxG = 0;
  for (let y = 0; y < rh; y++) {
    const sy = roi.y + y;
    for (let x = 0; x < rw; x++) {
      const idx = (sy * WORK_W + (roi.x + x)) * 4;
      const g = (data[idx] * 77 + data[idx + 1] * 150 + data[idx + 2] * 29) >> 8;
      gray[y * rw + x] = g;
      if (g < minG) minG = g;
      if (g > maxG) maxG = g;
    }
  }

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
    thresh = Math.max(40, Math.min(210, normSum / norm.length - 24));
  } else {
    norm.set(gray);
    thresh = 128;
  }

  const histRaw = new Uint32Array(64);
  let histMax = 1;
  for (let i = 0; i < norm.length; i++) {
    const b = norm[i] >> 2;
    const c = ++histRaw[b];
    if (c > histMax) histMax = c;
  }
  const hist = Array.from(histRaw, (v) => v / histMax);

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

  const edgePoints = [];
  let perim = 0;
  for (let y = 1; y < rh - 1; y++) {
    const rowOff = y * rw;
    for (let x = 1; x < rw - 1; x++) {
      const p = rowOff + x;
      if (mask[p]) {
        if (!mask[p - 1] || !mask[p + 1] || !mask[p - rw] || !mask[p + rw]) {
          perim++;
          edgePoints.push([roi.x + x, roi.y + y]);
        }
      } else {
        const gx = Math.abs(norm[p + 1] - norm[p - 1]);
        const gy = Math.abs(norm[p + rw] - norm[p - rw]);
        if (gx + gy > 68) {
          edgePoints.push([roi.x + x, roi.y + y]);
        }
      }
    }
  }

  const bw = bx1 >= bx0 ? bx1 - bx0 + 1 : 0;
  const bh = by1 >= by0 ? by1 - by0 + 1 : 0;
  const moments = computeMaskMoments(mask, rw, rh, area, sumX, sumY);

  let activeTpl = templateState && templateState.mask ? templateState : null;
  let evalMask = mask;
  let alignUsed = false;
  let alignRad = 0;

  if (activeTpl && activeTpl.mask.length === mask.length && area > 2000 && usePoseAlign && activeTpl.cx !== undefined) {
    const rawDiff = countMaskDiff(mask, activeTpl.mask);
    let bestDiff = rawDiff;
    const dRad = normalizeRad(moments.angleRad - (activeTpl.angleRad || 0));
    const needRot = moments.orientedAspect >= 1.08 && Math.abs(dRad) >= (2 * Math.PI) / 180;
    const needShift = Math.hypot(moments.cx - activeTpl.cx, moments.cy - activeTpl.cy) >= 2.0;

    if (needShift || needRot) {
      const mShift = warpMaskToTemplate(mask, rw, rh, moments.cx, moments.cy, activeTpl.cx, activeTpl.cy, 0);
      const shiftDiff = countMaskDiff(mShift, activeTpl.mask);
      if (shiftDiff < bestDiff * 0.85) {
        evalMask = mShift;
        alignUsed = true;
        alignRad = 0;
        bestDiff = shiftDiff;
      }
    }
    if (needRot) {
      const m1 = warpMaskToTemplate(mask, rw, rh, moments.cx, moments.cy, activeTpl.cx, activeTpl.cy, dRad);
      const d1 = countMaskDiff(m1, activeTpl.mask);
      const m2 = warpMaskToTemplate(mask, rw, rh, moments.cx, moments.cy, activeTpl.cx, activeTpl.cy, dRad + Math.PI);
      const d2 = countMaskDiff(m2, activeTpl.mask);
      const mRot = d2 < d1 ? m2 : m1;
      const rDiff = d2 < d1 ? d2 : d1;
      const rRad = d2 < d1 ? dRad + Math.PI : dRad;
      if (rDiff < bestDiff * 0.85) {
        evalMask = mRot;
        alignUsed = true;
        alignRad = rRad;
        bestDiff = rDiff;
      }
    }
  }

  let evalPerim = perim;
  let aspect = bw > 0 && bh > 0 ? Math.max(bw, bh) / Math.min(bw, bh) : 0;
  if (alignUsed) {
    const mf = measureMaskFeatures(evalMask, rw, rh);
    if (mf.perim > 0) evalPerim = mf.perim;
    if (mf.aspect > 0) aspect = mf.aspect;
  }
  const circularity = evalPerim > 0 ? Math.min(1.0, (4 * Math.PI * area) / (evalPerim * evalPerim)) : 0;
  const alignedSegments = extractStraightSegments(evalMask, rw, rh);
  const segments = alignUsed && activeTpl
    ? alignedSegments.map((s) => {
        const [x1, y1] = mapPointFromTpl(s.x1, s.y1, activeTpl.cx, activeTpl.cy, moments.cx, moments.cy, alignRad);
        const [x2, y2] = mapPointFromTpl(s.x2, s.y2, activeTpl.cx, activeTpl.cy, moments.cx, moments.cy, alignRad);
        return { x1, y1, x2, y2 };
      })
    : alignedSegments;

  if (!activeTpl && area > 3200) {
    activeTpl = {
      mask: new Uint8Array(mask),
      area,
      perim: evalPerim,
      circularity,
      aspect,
      segCnt: alignedSegments.length,
      cx: moments.cx,
      cy: moments.cy,
      angleRad: moments.angleRad,
      angleDeg: (moments.angleRad * 180) / Math.PI,
    };
  }

  const defectRects = [];
  if (activeTpl && activeTpl.mask.length === evalMask.length && area > 2000) {
    const diffThresh = Number(tol?.diffThresh ?? 65);
    const cellDiffRatio = Math.max(0.18, Math.min(0.75, 0.42 * (diffThresh / 65)));
    const minDefectCells = diffThresh <= 45 ? 2 : diffThresh >= 95 ? 6 : 4;
    const cell = 24;
    const cols = Math.floor(rw / cell);
    const rows = Math.floor(rh / cell);
    const diffGrid = new Uint8Array(cols * rows);
    for (let cy = 0; cy < rows; cy++) {
      for (let cx = 0; cx < cols; cx++) {
        let diffPix = 0;
        for (let dy = 0; dy < cell; dy++) {
          const off = (cy * cell + dy) * rw + cx * cell;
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
            const pts = [
              mapPointFromTpl(rx0, ry0, activeTpl.cx, activeTpl.cy, moments.cx, moments.cy, alignRad),
              mapPointFromTpl(rx0 + rbw, ry0, activeTpl.cx, activeTpl.cy, moments.cx, moments.cy, alignRad),
              mapPointFromTpl(rx0, ry0 + rbh, activeTpl.cx, activeTpl.cy, moments.cx, moments.cy, alignRad),
              mapPointFromTpl(rx0 + rbw, ry0 + rbh, activeTpl.cx, activeTpl.cy, moments.cx, moments.cy, alignRad),
            ];
            const mx0 = Math.max(0, Math.round(Math.min(...pts.map((p) => p[0]))));
            const my0 = Math.max(0, Math.round(Math.min(...pts.map((p) => p[1]))));
            const mx1 = Math.min(rw, Math.round(Math.max(...pts.map((p) => p[0]))));
            const my1 = Math.min(rh, Math.round(Math.max(...pts.map((p) => p[1]))));
            defectRects.push([roi.x + mx0, roi.y + my0, Math.max(12, mx1 - mx0), Math.max(12, my1 - my0)]);
          } else {
            defectRects.push([roi.x + rx0, roi.y + ry0, rbw, rbh]);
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
    } else if (defectRects.length > 0) {
      isOk = false;
      reason = "DEFECT_LOC";
    }
  }

  const cycleMs = Math.max(4.2, performance.now() - t0 + 14.0);
  const throughput = 1000 / cycleMs;
  let viz3d = null;

  if (outCtx) {
    viz3d = buildViz3dGrid(norm, mask, evalMask, activeTpl?.mask || null, rw, rh);
    if (viewMode === "binary" || viewMode === "diff") {
      // 生成二值掩膜图或模板差分高亮图，用于直观展示底层视觉处理过程
      const visImg = outCtx.createImageData(WORK_W, WORK_H);
      const vd = visImg.data;
      for (let i = 0; i < vd.length; i += 4) {
        vd[i] = 16; vd[i + 1] = 19; vd[i + 2] = 24; vd[i + 3] = 255;
      }
      for (let y = 0; y < rh; y++) {
        for (let x = 0; x < rw; x++) {
          const p = y * rw + x;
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
      outCtx.putImageData(frame, 0, 0);
    }
    if (showEdges && viewMode === "overlay") {
      outCtx.fillStyle = "rgba(43, 180, 220, 0.85)";
      for (let i = 0; i < edgePoints.length; i += 2) {
        outCtx.fillRect(edgePoints[i][0], edgePoints[i][1], 3, 3);
      }
    }
    drawCornerRoi(outCtx, roi.x, roi.y, roi.w, roi.h, useLightComp ? "#2b7de9" : "#8b93a6");

    if (bw > 0) {
      outCtx.strokeStyle = isOk ? "#2ea043" : "#da3633";
      outCtx.lineWidth = 4;
      outCtx.strokeRect(roi.x + bx0, roi.y + by0, bw, bh);
      const mcx = roi.x + sumX / area;
      const mcy = roi.y + sumY / area;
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

  const poseDx = alignUsed && activeTpl && activeTpl.cx !== undefined ? Math.round(moments.cx - activeTpl.cx) : 0;
  const poseDy = alignUsed && activeTpl && activeTpl.cy !== undefined ? Math.round(moments.cy - activeTpl.cy) : 0;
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
    defects: defectRects.length,
    defectRects,
    cycle_ms: cycleMs,
    throughput,
    mask,
    cx: moments.cx,
    cy: moments.cy,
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
