export const WORK_W = 1280;
export const WORK_H = 960;

export function createDefaultRoi() {
  return { x: 220, y: 156, w: 840, h: 648 };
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
        if (topStart >= 0 && x - topStart >= 96) {
          segs.push({ x1: topStart, y1: y, x2: x, y2: y });
        }
        topStart = -1;
      }
      if (mask[p] && !mask[p + rw]) {
        if (botStart < 0) botStart = x;
      } else {
        if (botStart >= 0 && x - botStart >= 96) {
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
        if (leftStart >= 0 && y - leftStart >= 96) {
          segs.push({ x1: x, y1: leftStart, x2: x, y2: y });
        }
        leftStart = -1;
      }
      if (mask[p] && !mask[p + 1]) {
        if (rightStart < 0) rightStart = y;
      } else {
        if (rightStart >= 0 && y - rightStart >= 96) {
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
        Math.abs(m.x1 - s.x1) < 16 &&
        Math.abs(m.y1 - s.y1) < 16 &&
        Math.abs(m.x2 - s.x2) < 16 &&
        Math.abs(m.y2 - s.y2) < 16
    );
    if (!dup) merged.push(s);
  }
  return merged;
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

  const cx = 640;
  const cy = 480;
  let pw = 460;
  let ph = 332;
  if (preset === "oversize") {
    pw = 350;
    ph = 256;
  } else if (preset === "skew") {
    pw = 500;
    ph = 220;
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
  if (!activeTpl && area > 3200) {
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
  if (activeTpl && activeTpl.mask.length === mask.length && area > 2000) {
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

    for (const [dx, dy, dw, dh] of defectRects) {
      outCtx.strokeStyle = "#da3633";
      outCtx.lineWidth = 4;
      outCtx.strokeRect(dx, dy, dw, dh);
      outCtx.fillStyle = "rgba(218, 54, 51, 0.22)";
      outCtx.fillRect(dx, dy, dw, dh);
      outCtx.fillStyle = "#da3633";
      outCtx.fillRect(dx, Math.max(6, dy - 30), 116, 26);
      outCtx.fillStyle = "#ffffff";
      outCtx.font = "bold 16px Microsoft YaHei, sans-serif";
      outCtx.fillText("缺料/缺陷", dx + 10, Math.max(24, dy - 11));
    }

    if (dragBox) {
      outCtx.strokeStyle = "#d29922";
      outCtx.lineWidth = 3;
      outCtx.setLineDash([10, 6]);
      outCtx.strokeRect(dragBox.x, dragBox.y, dragBox.w, dragBox.h);
      outCtx.setLineDash([]);
    }

    // 光学暗角微遮罩（仅做视觉取景景深）
    const vig = outCtx.createRadialGradient(WORK_W / 2, WORK_H / 2, WORK_H * 0.35, WORK_W / 2, WORK_H / 2, WORK_W * 0.72);
    vig.addColorStop(0, "rgba(0, 0, 0, 0)");
    vig.addColorStop(1, "rgba(6, 9, 14, 0.28)");
    outCtx.fillStyle = vig;
    outCtx.fillRect(0, 0, WORK_W, WORK_H);

    // 极简半透明角标 HUD（替代生硬黑条）
    outCtx.fillStyle = "rgba(13, 16, 22, 0.78)";
    outCtx.fillRect(16, 14, 272, 34);
    outCtx.strokeStyle = "rgba(88, 166, 255, 0.35)";
    outCtx.lineWidth = 1.5;
    outCtx.strokeRect(16, 14, 272, 34);
    outCtx.fillStyle = "#dbe4f0";
    outCtx.font = "600 17px 'Microsoft YaHei UI', Consolas, sans-serif";
    outCtx.fillText("GC2093 · 1280×960 HD", 28, 37);

    outCtx.fillStyle = isOk ? "rgba(35, 134, 54, 0.9)" : "rgba(218, 54, 51, 0.92)";
    outCtx.fillRect(986, 14, 278, 34);
    outCtx.strokeStyle = isOk ? "rgba(110, 231, 183, 0.45)" : "rgba(252, 165, 165, 0.45)";
    outCtx.strokeRect(986, 14, 278, 34);
    outCtx.fillStyle = "#ffffff";
    outCtx.font = "bold 18px 'Cascadia Mono', Consolas, monospace";
    outCtx.fillText(`${isOk ? "OK" : "NG"} [${reason}]`, 1002, 37);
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
