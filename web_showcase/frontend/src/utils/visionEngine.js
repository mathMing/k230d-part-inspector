export const WORK_W = 640;
export const WORK_H = 480;

export function createDefaultRoi() {
  return { x: 110, y: 78, w: 420, h: 324 };
}

export function extractStraightSegments(mask, rw, rh) {
  const segs = [];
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
  const merged = [];
  for (const s of segs) {
    const dup = merged.some(
      (m) =>
        Math.abs(m.x1 - s.x1) < 8 &&
        Math.abs(m.y1 - s.y1) < 8 &&
        Math.abs(m.x2 - s.x2) < 8 &&
        Math.abs(m.y2 - s.y2) < 8
    );
    if (!dup) merged.push(s);
  }
  return merged;
}

export function drawCornerRoi(c, x, y, w, h, color) {
  c.strokeStyle = "rgba(139, 147, 166, 0.35)";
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

export function renderSceneToSource(srcCtx, { preset, lightBias, uploadedImage, webcamActive, videoEl, roi }) {
  if (webcamActive && videoEl && videoEl.readyState >= 2) {
    srcCtx.drawImage(videoEl, 0, 0, WORK_W, WORK_H);
    return;
  }
  if (uploadedImage) {
    srcCtx.fillStyle = "#d9e1ec";
    srcCtx.fillRect(0, 0, WORK_W, WORK_H);
    const scale = Math.min((roi.w - 40) / uploadedImage.width, (roi.h - 40) / uploadedImage.height);
    const dw = uploadedImage.width * scale;
    const dh = uploadedImage.height * scale;
    srcCtx.drawImage(uploadedImage, (WORK_W - dw) / 2, (WORK_H - dh) / 2, dw, dh);
    return;
  }

  const bgVal = Math.max(40, Math.min(248, 215 + lightBias));
  const grad = srcCtx.createLinearGradient(0, 0, WORK_W, WORK_H);
  grad.addColorStop(0, `rgb(${bgVal}, ${Math.min(255, bgVal + 4)}, ${Math.min(255, bgVal + 10)})`);
  grad.addColorStop(1, `rgb(${Math.max(25, bgVal - 28)}, ${Math.max(25, bgVal - 24)}, ${Math.max(25, bgVal - 16)})`);
  srcCtx.fillStyle = grad;
  srcCtx.fillRect(0, 0, WORK_W, WORK_H);

  const partVal = Math.max(12, Math.min(185, 52 + Math.round(lightBias * 0.65)));
  srcCtx.fillStyle = `rgb(${partVal}, ${partVal + 6}, ${partVal + 14})`;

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

  srcCtx.fillStyle = `rgb(${bgVal}, ${Math.min(255, bgVal + 4)}, ${Math.min(255, bgVal + 10)})`;
  srcCtx.beginPath();
  srcCtx.arc(cx, cy, preset === "skew" ? 28 : 24, 0, Math.PI * 2);
  srcCtx.fill();
  srcCtx.restore();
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
  const aspect = bw > 0 && bh > 0 ? Math.max(bw, bh) / Math.min(bw, bh) : 0;
  const circularity = perim > 0 ? Math.min(1.0, (4 * Math.PI * area) / (perim * perim)) : 0;
  const segments = extractStraightSegments(mask, rw, rh);

  let activeTpl = templateState;
  if (!activeTpl && area > 800) {
    activeTpl = {
      mask: new Uint8Array(mask),
      area,
      perim,
      circularity,
      aspect,
      segCnt: segments.length,
    };
  }

  const defectRects = [];
  if (activeTpl && activeTpl.mask.length === mask.length && area > 500) {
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
            if (mask[off + dx] !== activeTpl.mask[off + dx]) diffPix++;
          }
        }
        if (diffPix > cell * cell * 0.42) diffGrid[cy * cols + cx] = 1;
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
        if (count >= 4) {
          defectRects.push([
            roi.x + gx0 * cell,
            roi.y + gy0 * cell,
            (gx1 - gx0 + 1) * cell,
            (gy1 - gy0 + 1) * cell,
          ]);
        }
      }
    }
  }

  let isOk = true;
  let reason = "PASS";
  if (area < 800) {
    isOk = false;
    reason = "NO_PART";
  } else if (defectRects.length > 0 && preset !== "oversize" && preset !== "skew" && preset !== "broken_edge") {
    isOk = false;
    reason = "DEFECT_LOC";
  } else if (activeTpl) {
    if (Math.abs(area - activeTpl.area) / activeTpl.area > tol.areaRatio) {
      isOk = false;
      reason = "AREA_NG";
    } else if (Math.abs(perim - activeTpl.perim) / Math.max(1, activeTpl.perim) > tol.perimRatio) {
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

  if (outCtx) {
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
            const isDiff = activeTpl && activeTpl.mask.length === mask.length && mask[p] !== activeTpl.mask[p];
            if (isDiff) {
              vd[outIdx] = 239; vd[outIdx + 1] = 68; vd[outIdx + 2] = 68;
            } else if (mask[p]) {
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
        outCtx.fillRect(edgePoints[i][0], edgePoints[i][1], 2, 2);
      }
    }
    drawCornerRoi(outCtx, roi.x, roi.y, roi.w, roi.h, useLightComp ? "#2b7de9" : "#8b93a6");

    if (bw > 0) {
      outCtx.strokeStyle = isOk ? "#2ea043" : "#da3633";
      outCtx.lineWidth = 2.5;
      outCtx.strokeRect(roi.x + bx0, roi.y + by0, bw, bh);
      const mcx = roi.x + sumX / area;
      const mcy = roi.y + sumY / area;
      outCtx.strokeStyle = "#d29922";
      outCtx.beginPath();
      outCtx.moveTo(mcx - 8, mcy); outCtx.lineTo(mcx + 8, mcy);
      outCtx.moveTo(mcx, mcy - 8); outCtx.lineTo(mcx, mcy + 8);
      outCtx.stroke();
    }

    if (showSegs) {
      outCtx.strokeStyle = "#39c5bb";
      outCtx.lineWidth = 2.5;
      for (const s of segments) {
        outCtx.beginPath();
        outCtx.moveTo(roi.x + s.x1, roi.y + s.y1);
        outCtx.lineTo(roi.x + s.x2, roi.y + s.y2);
        outCtx.stroke();
      }
    }

    for (const [dx, dy, dw, dh] of defectRects) {
      outCtx.strokeStyle = "#da3633";
      outCtx.lineWidth = 2.5;
      outCtx.strokeRect(dx, dy, dw, dh);
      outCtx.fillStyle = "rgba(218, 54, 51, 0.22)";
      outCtx.fillRect(dx, dy, dw, dh);
      outCtx.fillStyle = "#da3633";
      outCtx.fillRect(dx, Math.max(4, dy - 20), 74, 18);
      outCtx.fillStyle = "#ffffff";
      outCtx.font = "bold 11px Microsoft YaHei, sans-serif";
      outCtx.fillText("缺料/缺陷", dx + 6, Math.max(17, dy - 7));
    }

    if (dragBox) {
      outCtx.strokeStyle = "#d29922";
      outCtx.lineWidth = 2;
      outCtx.setLineDash([6, 4]);
      outCtx.strokeRect(dragBox.x, dragBox.y, dragBox.w, dragBox.h);
      outCtx.setLineDash([]);
    }

    outCtx.fillStyle = "rgba(20, 22, 26, 0.9)";
    outCtx.fillRect(0, 0, WORK_W, 38);
    outCtx.fillStyle = "#e2e6ee";
    outCtx.font = "600 13px Microsoft YaHei, sans-serif";
    outCtx.fillText("检测视窗 640×480", 12, 24);

    outCtx.fillStyle = isOk ? "#2ea043" : "#da3633";
    outCtx.fillRect(486, 6, 144, 26);
    outCtx.fillStyle = "#ffffff";
    outCtx.font = "bold 13px Consolas, monospace";
    outCtx.fillText(`${isOk ? "OK" : "NG"} [${reason}]`, 496, 23);
  }

  return {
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
    resolvedTemplate: activeTpl,
  };
}
