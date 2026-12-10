# -*- coding: utf-8 -*-
"""
正点原子 K230D BOX · 案例 2：零件几何特征综合质检仪 — 本地展示平台后端
====================================================================
功能：
1. 静态页面托管（index.html / styles.css / app.js）
2. 质检台账与留证管理 API（/api/records, /api/archive, /api/export-csv）
3. 实时读取本地板端源码（/api/board-code）
4. 一键从 K230D BOX（COM9）增量同步 /sdcard/qc_box_v3 真机存档（/api/sync-board）
"""

import base64
import csv
import hashlib
import io
import json
import mimetypes
import os
import shutil
import socket
import struct
import threading
import time
import tokenize
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

mimetypes.add_type("application/wasm", ".wasm")
mimetypes.add_type("application/octet-stream", ".onnx")
mimetypes.add_type("text/javascript", ".mjs")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(BASE_DIR, "dist")
PROJECT_ROOT = os.path.dirname(BASE_DIR)
QC_DATA_DIR = os.path.join(BASE_DIR, "qc_data")
IMAGES_DIR = os.path.join(QC_DATA_DIR, "images")
CSV_PATH = os.path.join(QC_DATA_DIR, "qc_log.csv")
BOARD_CODE_PATH = os.path.join(PROJECT_ROOT, "case2_part_inspector.py")
MODEL_REPORT_PATH = os.path.join(PROJECT_ROOT, "k230d_ai", "out", "eval_report.json")
KMODEL_PATH = os.path.join(PROJECT_ROOT, "k230d_ai", "out", "part_cls.kmodel")

CSV_HEADERS = [
    "seq_id", "part_code", "timestamp", "status", "reason",
    "area", "perim", "circularity", "aspect", "seg_cnt",
    "defects", "cycle_ms", "image_file", "source",
    "pose_dx", "pose_dy", "pose_deg", "ai_label", "ai_conf",
    "ai_subtype", "anomaly_score", "ai_mode", "human_label", "straightness"
]

ARCHIVE_LOCK = threading.Lock()
WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WebSocketHub:
    """基于标准库实现的轻量 RFC 6455 WebSocket 广播中心。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = set()

    def add(self, conn):
        with self.lock:
            self.clients.add(conn)

    def remove(self, conn):
        with self.lock:
            self.clients.discard(conn)

    @staticmethod
    def encode_frame(payload_bytes, opcode=0x1):
        length = len(payload_bytes)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        return bytes(header) + payload_bytes

    def send_json(self, conn, data):
        frame = self.encode_frame(json.dumps(data, ensure_ascii=False).encode("utf-8"), opcode=0x1)
        conn.sendall(frame)

    def broadcast(self, data):
        frame = self.encode_frame(json.dumps(data, ensure_ascii=False).encode("utf-8"), opcode=0x1)
        with self.lock:
            targets = list(self.clients)
        dead = []
        for conn in targets:
            try:
                conn.sendall(frame)
            except OSError:
                dead.append(conn)
        if dead:
            with self.lock:
                for conn in dead:
                    self.clients.discard(conn)


WS_HUB = WebSocketHub()


def build_ws_snapshot(event="snapshot"):
    return {
        "type": "snapshot",
        "event": event,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "records": read_records(),
        "stream_status": STREAM_RECEIVER.get_status(),
        "preview": STREAM_RECEIVER.get_preview(),
    }


def broadcast_ws_state(event="update"):
    try:
        WS_HUB.broadcast(build_ws_snapshot(event))
    except Exception:
        pass


def ensure_storage():
    os.makedirs(IMAGES_DIR, exist_ok=True)
    if not os.path.exists(CSV_PATH):
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(CSV_HEADERS)
        seed_initial_demo_data()
        return

    with ARCHIVE_LOCK:
        with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        if not rows or rows[0] == CSV_HEADERS:
            return
        with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
            old_records = list(csv.DictReader(f))
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(CSV_HEADERS)
            for row in old_records:
                merged_row = {h: row.get(h, "") for h in CSV_HEADERS}
                if not merged_row["anomaly_score"]:
                    merged_row["anomaly_score"] = "0.0"
                if not merged_row["ai_mode"]:
                    merged_row["ai_mode"] = "tritask"
                if not merged_row["straightness"]:
                    merged_row["straightness"] = "0.0"
                writer.writerow([merged_row[h] for h in CSV_HEADERS])


def _make_svg_snapshot(part_code, status, reason, defect_box=None, seg_cnt=6):
    """生成高保真矢量快照（用于初次展示的离线演示数据，真机/仿真归档会保存真实 JPG/PNG）。"""
    is_ok = status == "OK"
    badge_bg = "#16a34a" if is_ok else "#dc2626"
    roi_col = "#06b6d4"
    part_stroke = "#22c55e" if is_ok else "#ef4444"
    defect_svg = ""
    if defect_box:
        dx, dy, dw, dh = defect_box
        defect_svg = (
            f'<rect x="{dx}" y="{dy}" width="{dw}" height="{dh}" fill="rgba(239,68,68,0.25)" '
            f'stroke="#ef4444" stroke-width="3"/>'
            f'<rect x="{dx}" y="{dy-20}" width="76" height="18" fill="#dc2626" rx="2"/>'
            f'<text x="{dx+6}" y="{dy-6}" fill="#ffffff" font-size="11" font-family="sans-serif">缺料/缺陷</text>'
        )
    notch = ""
    if reason == "DEFECT_LOC":
        notch = '<polygon points="245,115 290,115 290,165" fill="#0f172a"/>'
    elif reason == "EDGE_NG":
        notch = '<line x1="145" y1="245" x2="265" y2="245" stroke="#0f172a" stroke-width="8"/>'

    scale = 0.72 if reason == "AREA_NG" else 1.0
    cx, cy = 220, 180
    w, h = int(140 * scale), int(110 * scale)
    x0, y0 = cx - w // 2, cy - h // 2

    lines_svg = (
        f'<line x1="{x0}" y1="{y0}" x2="{x0+w}" y2="{y0}" stroke="#2dd4bf" stroke-width="2.5"/>'
        f'<line x1="{x0+w}" y1="{y0}" x2="{x0+w}" y2="{y0+h}" stroke="#2dd4bf" stroke-width="2.5"/>'
        f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0+h}" stroke="#2dd4bf" stroke-width="2.5"/>'
    )
    if reason != "EDGE_NG":
        lines_svg += f'<line x1="{x0}" y1="{y0+h}" x2="{x0+w}" y2="{y0+h}" stroke="#2dd4bf" stroke-width="2.5"/>'

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="440" height="340" viewBox="0 0 440 340">
  <rect width="440" height="340" fill="#0f172a"/>
  <rect x="20" y="34" width="400" height="286" fill="#1e293b" stroke="{roi_col}" stroke-width="1.5" stroke-dasharray="6 4"/>
  <rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#475569" stroke="{part_stroke}" stroke-width="2" rx="4"/>
  <circle cx="{cx}" cy="{cy}" r="18" fill="#0f172a" stroke="#38bdf8" stroke-width="2"/>
  {notch}
  {lines_svg}
  {defect_svg}
  <line x1="{cx-8}" y1="{cy}" x2="{cx+8}" y2="{cy}" stroke="#facc15" stroke-width="2"/>
  <line x1="{cx}" y1="{cy-8}" x2="{cx}" y2="{cy+8}" stroke="#facc15" stroke-width="2"/>
  <rect x="0" y="0" width="440" height="28" fill="#020617"/>
  <text x="10" y="18" fill="#e2e8f0" font-size="12" font-family="monospace">{part_code} | LSD:{seg_cnt}</text>
  <rect x="330" y="3" width="102" height="22" fill="{badge_bg}" rx="3"/>
  <text x="338" y="18" fill="#ffffff" font-size="12" font-weight="bold" font-family="monospace">{status} [{reason}]</text>
</svg>'''


def seed_initial_demo_data():
    """初始化 6 条示范流水数据，确保首次打开即呈现完整图表、3D 联合公差包络与留证画廊。"""
    samples = [
        (1, "P00001", "2026-12-03 14:20:11", "OK", "PASS", 31820, 742, 0.726, 1.27, 8, 0, 38.4, None, "AI_PASS", "good", 0.06, 1.4),
        (2, "P00002", "2026-12-03 14:20:45", "NG", "DEFECT_LOC", 28940, 788, 0.585, 1.28, 7, 1, 41.2, (240, 110, 56, 56), "AI_NG", "bent", 0.84, 4.8),
        (3, "P00003", "2026-12-03 14:21:18", "OK", "PASS", 31650, 738, 0.730, 1.28, 8, 0, 37.9, None, "AI_PASS", "good", 0.11, 1.6),
        (4, "P00004", "2026-12-03 14:22:03", "NG", "EDGE_NG", 31120, 765, 0.668, 1.29, 5, 0, 42.6, None, "AI_NG", "scratch", 0.89, 9.6),
        (5, "P00005", "2026-12-03 14:22:39", "NG", "AREA_NG", 19450, 564, 0.768, 1.26, 8, 0, 39.1, None, "GEO_ONLY", "", 0.21, 2.1),
        (6, "P00006", "2026-12-03 14:23:12", "OK", "PASS", 31910, 745, 0.722, 1.27, 8, 0, 36.8, None, "AI_PASS", "good", 0.14, 1.3),
    ]
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADERS)
        for sid, code, ts, st, rsn, area, perim, circ, asp, segs, defs, cyc, dbox, ai_lbl, ai_sub, asc, str_px in samples:
            img_name = f"{code}_{st}.svg"
            svg_content = _make_svg_snapshot(code, st, rsn, dbox, segs)
            with open(os.path.join(IMAGES_DIR, img_name), "w", encoding="utf-8") as imgf:
                imgf.write(svg_content)
            writer.writerow([sid, code, ts, st, rsn, area, perim, circ, asp, segs, defs, cyc, img_name, "demo", 0, 0, 0.0, ai_lbl, round(1.0 - asc if st == "OK" else asc, 3), ai_sub, asc, "tritask", "", str_px])


def read_records():
    ensure_storage()
    records = []
    with ARCHIVE_LOCK:
        with open(CSV_PATH, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    sid = int(row.get("seq_id", 0))
                    part_code = row.get("part_code", "")
                    img_file = row.get("image_file", "")
                    hm_3d_file = f"{part_code}_3d.json"
                    hm_3d_url = (
                        f"/qc_images/{hm_3d_file}"
                        if part_code and os.path.isfile(os.path.join(IMAGES_DIR, hm_3d_file))
                        else ""
                    )
                    records.append({
                        "id": sid,
                        "seq_id": sid,
                        "part_code": part_code,
                        "timestamp": row.get("timestamp", ""),
                        "status": row.get("status", "OK"),
                        "reason": row.get("reason", "PASS"),
                        "area": int(float(row.get("area", 0))),
                        "perim": int(float(row.get("perim", 0))),
                        "circularity": float(row.get("circularity", 0)),
                        "aspect": float(row.get("aspect", 0)),
                        "seg_cnt": int(float(row.get("seg_cnt", 0))),
                        "defects": int(float(row.get("defects", 0))),
                        "cycle_ms": float(row.get("cycle_ms", 0)),
                        "image_file": img_file,
                        "image_url": f"/qc_images/{img_file}" if img_file else "",
                        "heatmap_3d_url": hm_3d_url,
                        "source": row.get("source", "demo"),
                        "pose_dx": int(float(row.get("pose_dx") or 0)),
                        "pose_dy": int(float(row.get("pose_dy") or 0)),
                        "pose_deg": float(row.get("pose_deg") or 0.0),
                        "ai_label": row.get("ai_label") or "GEO_ONLY",
                        "ai_conf": float(row.get("ai_conf") or 0.0),
                        "ai_subtype": row.get("ai_subtype") or "",
                        "anomaly_score": float(row.get("anomaly_score") or 0.0),
                        "ai_mode": row.get("ai_mode") or "tritask",
                        "human_label": row.get("human_label") or "",
                        "straightness": float(row.get("straightness") or 0.0),
                    })
                except ValueError:
                    continue
    return records


def append_archive_record(payload):
    ensure_storage()
    with ARCHIVE_LOCK:
        max_id = 0
        with open(CSV_PATH, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    sid = int(row.get("seq_id", 0))
                    if sid > max_id:
                        max_id = sid
                except ValueError:
                    pass

        next_id = max_id + 1
        part_code = f"P{next_id:05d}"
        status = "OK" if payload.get("status") == "OK" else "NG"
        reason = str(payload.get("reason", "PASS"))[:24]
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        img_name = ""

        data_url = payload.get("image_data_url", "")
        if data_url and "," in data_url:
            header, b64_data = data_url.split(",", 1)
            ext = "jpg" if "jpeg" in header or "jpg" in header else "png"
            img_name = f"{part_code}_{status}.{ext}"
            img_path = os.path.join(IMAGES_DIR, img_name)
            with open(img_path, "wb") as imgf:
                imgf.write(base64.b64decode(b64_data))

        row_dict = {
            "id": next_id,
            "seq_id": next_id,
            "part_code": part_code,
            "timestamp": ts,
            "status": status,
            "reason": reason,
            "area": int(payload.get("area", 0)),
            "perim": int(payload.get("perim", 0)),
            "circularity": round(float(payload.get("circularity", 0.0)), 3),
            "aspect": round(float(payload.get("aspect", 0.0)), 3),
            "seg_cnt": int(payload.get("seg_cnt", 0)),
            "defects": int(payload.get("defects", 0)),
            "cycle_ms": round(float(payload.get("cycle_ms", 0.0)), 1),
            "image_file": img_name,
            "image_url": f"/qc_images/{img_name}" if img_name else "",
            "source": str(payload.get("source", "sim")),
            "pose_dx": int(float(payload.get("pose_dx", 0) or 0)),
            "pose_dy": int(float(payload.get("pose_dy", 0) or 0)),
            "pose_deg": round(float(payload.get("pose_deg", 0.0) or 0.0), 1),
            "ai_label": str(payload.get("ai_label", "GEO_ONLY") or "GEO_ONLY")[:24],
            "ai_conf": round(float(payload.get("ai_conf", 0.0) or 0.0), 3),
            "ai_subtype": str(payload.get("ai_subtype", "") or "")[:16],
            "anomaly_score": round(float(payload.get("anomaly_score", 0.0) or 0.0), 4),
            "ai_mode": str(payload.get("ai_mode", "tritask") or "tritask")[:16],
            "human_label": str(payload.get("human_label", "") or "")[:16],
            "straightness": round(float(payload.get("straightness", 0.0) or 0.0), 2),
        }

        with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([row_dict[k] for k in CSV_HEADERS])

        hm_b64 = str(payload.get("ai_heatmap_b64", "") or "").strip()
        hm_shape = payload.get("ai_heatmap_shape") or []
        if hm_b64:
            try:
                sidecar_path = os.path.join(IMAGES_DIR, f"{part_code}_3d.json")
                with open(sidecar_path, "w", encoding="utf-8") as sf:
                    json.dump({
                        "part_code": part_code,
                        "shape": hm_shape if len(hm_shape) == 2 else [28, 28],
                        "b64": hm_b64,
                        "ai_mode": row_dict["ai_mode"],
                        "ai_subtype": row_dict["ai_subtype"],
                        "anomaly_score": row_dict["anomaly_score"],
                    }, sf, ensure_ascii=False)
                row_dict["heatmap_3d_url"] = f"/qc_images/{part_code}_3d.json"
            except Exception:
                row_dict["heatmap_3d_url"] = ""
        else:
            row_dict["heatmap_3d_url"] = ""

        return row_dict


def update_record_human_label(seq_id, human_label):
    ensure_storage()
    try:
        target_id = int(seq_id)
    except Exception:
        return {"ok": False, "message": "无效的流水号 seq_id"}
    lbl = str(human_label or "").strip().upper()
    if lbl not in ("OK", "NG", "EXCLUDE", ""):
        return {"ok": False, "message": f"不支持的复核标签: {lbl}"}

    updated = False
    with ARCHIVE_LOCK:
        with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(CSV_HEADERS)
            for row in rows:
                try:
                    if int(row.get("seq_id", 0)) == target_id:
                        row["human_label"] = lbl
                        updated = True
                except Exception:
                    pass
                writer.writerow([row.get(h, "") for h in CSV_HEADERS])
    if not updated:
        return {"ok": False, "message": f"未找到流水号 #{target_id}"}
    return {"ok": True, "seq_id": target_id, "human_label": lbl}


def export_custom_dataset(include_unreviewed_real=True):
    ensure_storage()
    custom_dir = os.path.join(PROJECT_ROOT, "datasets", "custom_board")
    good_dir = os.path.join(custom_dir, "good")
    ng_dir = os.path.join(custom_dir, "ng")
    os.makedirs(good_dir, exist_ok=True)
    os.makedirs(ng_dir, exist_ok=True)
    for d in (good_dir, ng_dir):
        for fn in os.listdir(d):
            if fn.lower().endswith((".jpg", ".jpeg", ".png")):
                try:
                    os.remove(os.path.join(d, fn))
                except OSError:
                    pass

    manifest = []
    ok_cnt = 0
    ng_cnt = 0
    skip_cnt = 0
    records = read_records()
    for r in records:
        h = (r.get("human_label") or "").strip().upper()
        if h == "EXCLUDE":
            skip_cnt += 1
            continue
        img_file = r.get("image_file") or ""
        if not img_file or img_file.lower().endswith(".svg"):
            skip_cnt += 1
            continue
        src_path = os.path.join(IMAGES_DIR, img_file)
        if not os.path.isfile(src_path):
            skip_cnt += 1
            continue
        if h in ("OK", "NG"):
            final_lbl = h
        elif include_unreviewed_real:
            final_lbl = "OK" if r.get("status") == "OK" else "NG"
        else:
            skip_cnt += 1
            continue
        dst_dir = good_dir if final_lbl == "OK" else ng_dir
        dst_name = f"seq_{int(r['seq_id']):05d}_{os.path.basename(img_file)}"
        shutil.copy2(src_path, os.path.join(dst_dir, dst_name))
        if final_lbl == "OK":
            ok_cnt += 1
        else:
            ng_cnt += 1
        manifest.append({
            "seq_id": r["seq_id"],
            "file": f"{'good' if final_lbl == 'OK' else 'ng'}/{dst_name}",
            "label": 0 if final_lbl == "OK" else 1,
            "human_label": h,
            "source": r.get("source", ""),
        })

    manifest_path = os.path.join(custom_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as mf:
        json.dump({
            "good_count": ok_cnt,
            "ng_count": ng_cnt,
            "skipped": skip_cnt,
            "items": manifest,
        }, mf, ensure_ascii=False, indent=2)

    return {
        "ok": True,
        "good_count": ok_cnt,
        "ng_count": ng_cnt,
        "skipped": skip_cnt,
        "total": ok_cnt + ng_cnt,
        "out_dir": custom_dir,
        "cli_cmd": "python k230d_ai/finetune_custom.py --compile-kmodel",
        "message": f"已导出真机微调集: 良品 {ok_cnt} 张 + 缺陷 {ng_cnt} 张 (过滤 {skip_cnt} 条)",
    }


def sync_from_k230d_board(port="COM9"):
    """尝试通过串口从 K230D BOX 拉取 /data/qc_case2 或 /sdcard/qc_case2 的真机数据。"""
    try:
        import serial
    except ImportError:
        return {"ok": False, "code": "NO_PYSERIAL", "message": "后端未安装 pyserial，请使用 uv run --with pyserial 启动或使用网页演示模式。"}

    try:
        ser = serial.Serial(port, 115200, timeout=1.5)
    except Exception as e:
        err_msg = str(e)
        if "PermissionError" in err_msg or "拒绝访问" in err_msg or "Access" in err_msg:
            return {
                "ok": False,
                "code": "PORT_BUSY",
                "message": f"{port} 正被 CanMV IDE 占用。请先在 CanMV IDE 左下角点击「断开连接」，再点击此处同步真机数据。"
            }
        return {"ok": False, "code": "PORT_ERR", "message": f"无法打开串口 {port}: {err_msg}"}

    try:
        ser.write(b"\r\x03\x03\r")
        time.sleep(0.35)
        ser.read_all()

        probe_cmd = (
            "import uos, ujson; hit = []; "
            "exec(\"for d in ['/data/qc_archive','/sdcard/qc_archive','/sdcard/qc_box_v3','/data/qc_box_v3','/sdcard/qc_case2']:\\n try:\\n  uos.stat(d+'/qc_log.csv');hit.append(d)\\n except:pass\"); "
            "print('__SYNC_DIR__:' + ujson.dumps(hit))\r\n"
        )
        ser.write(probe_cmd.encode("utf-8"))
        time.sleep(0.6)
        raw = ser.read_all().decode("utf-8", errors="replace")

        target_dir = None
        for line in raw.splitlines():
            if "__SYNC_DIR__:" in line:
                arr = json.loads(line.split("__SYNC_DIR__:", 1)[1].strip())
                if arr:
                    target_dir = arr[0]
                    break

        if not target_dir:
            return {
                "ok": False,
                "code": "NO_BOARD_DATA",
                "message": "已连通 K230D BOX，但板载 /sdcard/qc_box_v3 等目录尚无质检存档数据。请先运行板端脚本并触发至少一次质检存档。"
            }

        # 读取板端 qc_log.csv
        read_csv_cmd = (
            f"import ubinascii; "
            f"data = open('{target_dir}/qc_log.csv', 'rb').read(); "
            f"print('__CSV_B64__:' + ubinascii.b2a_base64(data).decode().strip())\r\n"
        )
        ser.write(read_csv_cmd.encode("utf-8"))
        time.sleep(0.8)
        csv_raw = ser.read_all().decode("utf-8", errors="replace")
        csv_b64 = ""
        for line in csv_raw.splitlines():
            if "__CSV_B64__:" in line:
                csv_b64 = line.split("__CSV_B64__:", 1)[1].strip()
                break

        if not csv_b64:
            return {"ok": False, "code": "READ_CSV_FAIL", "message": "找到板端目录，但读取 qc_log.csv 失败。"}

        board_csv_text = base64.b64decode(csv_b64).decode("utf-8", errors="replace")
        board_rows = list(csv.DictReader(board_csv_text.splitlines()))

        # 列出并下载板端图片
        ls_cmd = f"import uos, ujson; print('__IMGS__:' + ujson.dumps(uos.listdir('{target_dir}/images')))\r\n"
        ser.write(ls_cmd.encode("utf-8"))
        time.sleep(0.5)
        ls_raw = ser.read_all().decode("utf-8", errors="replace")
        board_imgs = []
        for line in ls_raw.splitlines():
            if "__IMGS__:" in line:
                board_imgs = json.loads(line.split("__IMGS__:", 1)[1].strip())
                break

        downloaded_imgs = set()
        for img_name in board_imgs[:30]:
            local_path = os.path.join(IMAGES_DIR, "k230d_" + img_name)
            if os.path.isfile(local_path) and os.path.getsize(local_path) > 0:
                downloaded_imgs.add(img_name)
                continue
            fetch_cmd = (
                f"import ubinascii; "
                f"b = open('{target_dir}/images/{img_name}', 'rb').read(); "
                f"print('__IMG_START__'); print(ubinascii.b2a_base64(b).decode().replace('\\n','')); print('__IMG_END__')\r\n"
            )
            ser.write(fetch_cmd.encode("utf-8"))
            buf = ""
            deadline = time.time() + 4.0
            while time.time() < deadline:
                chunk = ser.read_all().decode("utf-8", errors="replace")
                if chunk:
                    buf += chunk
                    if "__IMG_END__" in buf:
                        break
                time.sleep(0.08)
            if "__IMG_START__" in buf and "__IMG_END__" in buf:
                b64_part = buf.split("__IMG_START__", 1)[1].split("__IMG_END__", 1)[0].strip()
                try:
                    img_bytes = base64.b64decode(b64_part)
                    with open(local_path, "wb") as out_f:
                        out_f.write(img_bytes)
                    downloaded_imgs.add(img_name)
                except Exception:
                    pass

        with ARCHIVE_LOCK:
            with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(CSV_HEADERS)
                for r in board_rows:
                    code = r.get("part_code", "")
                    st = r.get("status", "OK")
                    orig_img = f"{code}_{st}.jpg"
                    local_img = ("k230d_" + orig_img) if orig_img in downloaded_imgs else ""
                    row_out = {
                        "seq_id": r.get("seq_id", 0),
                        "part_code": code,
                        "timestamp": f"板端tick {r.get('tick_ms', '')}",
                        "status": st,
                        "reason": r.get("reason", ""),
                        "area": r.get("area", 0),
                        "perim": r.get("perim", 0),
                        "circularity": r.get("circularity", 0),
                        "aspect": r.get("aspect", 0),
                        "seg_cnt": r.get("seg_cnt", 0),
                        "defects": r.get("defects", 0),
                        "cycle_ms": r.get("cycle_ms", 0),
                        "image_file": local_img,
                        "source": "k230d",
                        "pose_dx": r.get("pose_dx", 0),
                        "pose_dy": r.get("pose_dy", 0),
                        "pose_deg": r.get("pose_deg", 0.0),
                        "ai_label": r.get("ai_label", "GEO_ONLY") or "GEO_ONLY",
                        "ai_conf": r.get("ai_conf", 0.0),
                        "ai_subtype": r.get("ai_subtype", ""),
                        "anomaly_score": r.get("anomaly_score", 0.0),
                        "ai_mode": r.get("ai_mode", "tritask") or "tritask",
                        "human_label": r.get("human_label", ""),
                        "straightness": r.get("straightness", 0.0),
                    }
                    writer.writerow([row_out[h] for h in CSV_HEADERS])

        return {
            "ok": True,
            "board_dir": target_dir,
            "synced_records": len(board_rows),
            "synced_images": len(downloaded_imgs),
            "message": f"已成功从 K230D ({target_dir}) 同步 {len(board_rows)} 条真机记录与 {len(downloaded_imgs)} 张留证图像。"
        }
    except Exception as e:
        return {"ok": False, "code": "SYNC_ERR", "message": f"同步过程异常: {e}"}
    finally:
        try:
            ser.close()
        except Exception:
            pass


class BoardStreamReceiver:
    """在本机端通过 COM9 运行板端脚本并实时接收回传的 JPEG 图像与台账数据（不写板载存储）。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.port = "COM9"
        self.baudrate = 921600
        self.ser = None
        self.thread = None
        self._tx_queue = []
        self.rx_count = 0
        self.preview_count = 0
        self.last_msg = "未启动"
        self.error = ""
        self.preview_b64 = ""
        self.preview_ts = 0

    def get_status(self):
        with self.lock:
            return {
                "ok": True,
                "running": self.running,
                "port": self.port,
                "rx_count": self.rx_count,
                "last_msg": self.last_msg,
                "error": self.error,
                "has_preview": bool(self.preview_b64),
            }

    def get_preview(self):
        with self.lock:
            return {
                "ok": True,
                "running": self.running,
                "image_data_url": f"data:image/jpeg;base64,{self.preview_b64}" if self.preview_b64 else "",
                "ts": self.preview_ts,
                "last_msg": self.last_msg,
            }

    def send_cmd(self, cmd):
        with self.lock:
            if not self.running:
                return {"ok": False, "message": "请先点击顶栏「连接」按钮联机开发板"}
            self._tx_queue.append((cmd.strip() + "\n").encode("utf-8"))
            return {"ok": True, "message": f"已下发指令 {cmd}"}

    def start(self, port="COM9", baudrate=921600):
        with self.lock:
            if self.running:
                return {"ok": True, "message": "实时接收已在运行中", "running": True}
            try:
                import serial
            except ImportError:
                return {"ok": False, "message": "缺少 pyserial，请用 uv run --with pyserial python server.py 启动"}

            if not os.path.exists(BOARD_CODE_PATH):
                return {"ok": False, "message": f"找不到板端源码: {BOARD_CODE_PATH}"}

            used_baud = int(baudrate or 921600)
            try:
                ser = serial.Serial(port, used_baud, timeout=0.08, write_timeout=3.0, dsrdtr=False, rtscts=False)
            except Exception as e:
                err = str(e)
                if "PermissionError" in err or "拒绝访问" in err or "Access" in err:
                    return {
                        "ok": False,
                        "message": f"{port} 正被 CanMV IDE 占用，请先在 CanMV IDE 左下角点击「断开连接」，再点击此处实时接收。"
                    }
                if used_baud != 115200:
                    try:
                        used_baud = 115200
                        ser = serial.Serial(port, used_baud, timeout=0.08, write_timeout=3.0, dsrdtr=False, rtscts=False)
                    except Exception as e2:
                        return {"ok": False, "message": f"无法打开 {port}: {e2}"}
                else:
                    return {"ok": False, "message": f"无法打开 {port}: {err}"}

            # 若板端已在实时推流中（例如仅上位机重连），直接无损接管串口流，避免重复 MediaManager.init()
            try:
                peek_buf = b""
                t_pk = time.time()
                while time.time() - t_pk < 0.85:
                    chunk_pk = ser.read(4096)
                    if chunk_pk:
                        peek_buf += chunk_pk
                        if b"__PC_PREVIEW__:" in peek_buf or b"__PC_ARCHIVE__:" in peek_buf:
                            print(f"[COM9] 检测到板端已在实时推流，直接无损接管串口 ({len(peek_buf)} B)", flush=True)
                            self.ser = ser
                            self.port = port
                            self.baudrate = used_baud
                            self.running = True
                            self._tx_queue = []
                            self.rx_count = 0
                            self.preview_count = 0
                            self.error = ""
                            self.last_msg = f"已无损接管 {port} ({used_baud} bps) 实时推流"
                            self.thread = threading.Thread(target=self._reader_loop, daemon=True)
                            self.thread.start()
                            return {"ok": True, "message": f"已无损接管 {port} 实时推流！", "running": True}
            except Exception:
                pass
            ser.timeout = 1.5

            # 读取本机当前最大流水号，确保板端回传编号无缝递增无重
            next_seq = 1
            for r in read_records():
                if r["seq_id"] >= next_seq:
                    next_seq = r["seq_id"] + 1

            with open(BOARD_CODE_PATH, "r", encoding="utf-8") as f:
                board_src = f.read()

            # 剥离文档字符串、注释与空行以缩减板端内存和传输载荷，并做 compile 校验
            try:
                lines = board_src.splitlines(True)
                line_chars = [list(ln) for ln in lines]
                prev_type = tokenize.NL
                for tok in tokenize.generate_tokens(io.StringIO(board_src).readline):
                    is_doc = (
                        tok.type == tokenize.STRING
                        and prev_type in (tokenize.INDENT, tokenize.NEWLINE, tokenize.NL, tokenize.ENCODING, tokenize.DEDENT)
                    )
                    if tok.type == tokenize.COMMENT or is_doc:
                        (sl, sc), (el, ec) = tok.start, tok.end
                        if sl == el:
                            for c in range(sc, ec):
                                line_chars[sl - 1][c] = ""
                        else:
                            for c in range(sc, len(line_chars[sl - 1])):
                                if line_chars[sl - 1][c] not in ("\r", "\n"):
                                    line_chars[sl - 1][c] = ""
                            for li in range(sl, el - 1):
                                line_chars[li] = []
                            for c in range(0, ec):
                                line_chars[el - 1][c] = ""
                    if tok.type not in (tokenize.NL, tokenize.COMMENT):
                        prev_type = tok.type
                stripped = "".join(
                    "".join(ch).rstrip() + "\n"
                    for ch in line_chars
                    if "".join(ch).strip()
                )
                # 将 4 空格缩进压缩为 1 空格，进一步缩减 ~15KB 载荷并保留完整语义
                compact_lines = []
                for ln in stripped.splitlines():
                    lead = len(ln) - len(ln.lstrip(" "))
                    if lead >= 4 and lead % 4 == 0:
                        compact_lines.append((" " * (lead // 4)) + ln[lead:])
                    else:
                        compact_lines.append(ln)
                compact_src = "\n".join(compact_lines) + "\n"
                compile(compact_src, "<board>", "exec")
                board_src_tx = compact_src
            except Exception:
                board_src_tx = board_src

            def _raw_exec(cmd_str, wait_s=3.0):
                raw_cmd = cmd_str.encode("utf-8")
                for off in range(0, len(raw_cmd), 256):
                    ser.write(raw_cmd[off:off + 256])
                    if off + 256 < len(raw_cmd):
                        time.sleep(0.005)
                ser.write(b"\x04")
                resp = b""
                deadline = time.time() + wait_s
                while time.time() < deadline:
                    n = ser.in_waiting
                    if n:
                        resp += ser.read(n)
                        if b"\x04>" in resp:
                            break
                    time.sleep(0.003)
                text = resp.decode("utf-8", errors="replace")
                ok = text.startswith("OK") and "\x04>" in text
                body = text[2:] if text.startswith("OK") else text
                parts = body.split("\x04", 2)
                out_txt = parts[0] if len(parts) > 0 else ""
                err_txt = parts[1] if len(parts) > 1 else ""
                if not (ok and (not err_txt.strip())):
                    print(f"[RAW_EXEC_FAIL] len={len(raw_cmd)} resp={resp[:200]!r}", flush=True)
                return ok and (not err_txt.strip()), out_txt.strip(), err_txt.strip()

            try:
                ser.reset_input_buffer()
                ser.reset_output_buffer()
                entered_raw = False
                for attempt in range(2):
                    ser.write(b"\r\x03\x03\r")
                    t_c = time.time()
                    prompt_buf = b""
                    while time.time() - t_c < 1.0:
                        n = ser.in_waiting
                        if n:
                            prompt_buf += ser.read(n)
                            if b">>>" in prompt_buf:
                                break
                        time.sleep(0.03)
                    ser.read_all()
                    ser.write(b"\x01")
                    raw_banner = b""
                    t_b = time.time()
                    while time.time() - t_b < 2.0:
                        n = ser.in_waiting
                        if n:
                            raw_banner += ser.read(n)
                            if b"raw REPL; CTRL-B to exit" in raw_banner and raw_banner.rstrip().endswith(b">"):
                                entered_raw = True
                                break
                        time.sleep(0.02)
                    if entered_raw:
                        break
                if not entered_raw:
                    ser.close()
                    return {"ok": False, "message": f"{port} 未进入 raw REPL（可能板端卡死），请按开发板 RST 复位后重试"}

                # 纯内存零写卡 AST 分块流控加载：按顶层语句/类/函数分批编译（跳过 __main__），彻底规避 MicroPython 单次编译大模块栈溢出与 USB 缓冲堵塞
                import ast as _ast
                import base64 as _b64

                src_lines = board_src_tx.splitlines(True)
                tree = _ast.parse(board_src_tx)
                raw_segments = []
                for node in tree.body:
                    seg = "".join(src_lines[node.lineno - 1 : node.end_lineno])
                    if "__name__" in seg and "__main__" in seg:
                        continue
                    node_name = getattr(node, "name", type(node).__name__)
                    raw_segments.append((node_name, seg))

                batches = []
                cur_names = []
                cur_segs = []
                cur_len = 0
                for node_name, seg in raw_segments:
                    if cur_segs and cur_len + len(seg) > 3500:
                        batches.append((",".join(cur_names[:3]), "".join(cur_segs)))
                        cur_names, cur_segs, cur_len = [], [], 0
                    cur_names.append(node_name)
                    cur_segs.append(seg)
                    cur_len += len(seg)
                    if cur_len >= 3500:
                        batches.append((",".join(cur_names[:3]), "".join(cur_segs)))
                        cur_names, cur_segs, cur_len = [], [], 0
                if cur_segs:
                    batches.append((",".join(cur_names[:3]), "".join(cur_segs)))

                print(f"[COM9] 纯内存 AST 分批加载：共 {len(batches)} 批 ({len(board_src_tx)} B)...", flush=True)
                ok_init, _, err_init = _raw_exec("import ubinascii, gc\n_b = []", wait_s=3.0)
                if not ok_init:
                    ser.write(b"\x02")
                    ser.close()
                    return {"ok": False, "message": f"板端初始化内存缓冲失败: {err_init or 'raw REPL timeout'}"}

                for bi, (bname, bsrc) in enumerate(batches, 1):
                    b64_seg = _b64.b64encode(bsrc.encode("utf-8")).decode("ascii")
                    b64_chunks = [b64_seg[i:i + 768] for i in range(0, len(b64_seg), 768)]
                    ok_clr, _, err_clr = _raw_exec("_b = []", wait_s=2.0)
                    if not ok_clr:
                        ser.write(b"\x02")
                        ser.close()
                        return {"ok": False, "message": f"批次 {bi}/{len(batches)} ({bname}) 清空失败: {err_clr or 'timeout'}"}
                    for ci, ch in enumerate(b64_chunks):
                        ok_ch, _, err_ch = _raw_exec(f"_b.append('{ch}')", wait_s=3.0)
                        if not ok_ch:
                            ser.write(b"\x02")
                            ser.close()
                            return {"ok": False, "message": f"批次 {bi}/{len(batches)} ({bname}) 第 {ci + 1} 块失败: {err_ch or 'timeout'}"}
                    ok_ex, out_ex, err_ex = _raw_exec(
                        "_s = ubinascii.a2b_base64(''.join(_b)).decode('utf-8')\n"
                        "_b = []\n"
                        "gc.collect()\n"
                        "_c = compile(_s, '<k230d_ram>', 'exec')\n"
                        "del _s\n"
                        "gc.collect()\n"
                        "exec(_c, globals())\n"
                        "del _c\n"
                        "gc.collect()\n"
                        "print(gc.mem_free())",
                        wait_s=12.0,
                    )
                    print(f"[COM9 BLOCK {bi}/{len(batches)}] {bname} ({len(bsrc)}B) -> ok={ok_ex} mem={out_ex!r} err={err_ex!r}", flush=True)
                    if not ok_ex:
                        ser.write(b"\x02")
                        ser.close()
                        return {"ok": False, "message": f"批次 {bi}/{len(batches)} ({bname}) 编译失败: {err_ex or out_ex or 'timeout'}"}

                ser.write(f"main(start_seq={next_seq}, host_connected=True, to_ide=False)\n".encode("utf-8") + b"\x04")

                # 等待 MicroPython raw REPL 返回 OK 与启动阶段日志，或捕获即刻异常
                ack_buf = b""
                t_a = time.time()
                while time.time() - t_a < 8.0:
                    n = ser.in_waiting
                    if n:
                        chunk_in = ser.read(n)
                        ack_buf += chunk_in
                        if any(tok in ack_buf for tok in (b"Traceback", b"SyntaxError", b"MemoryError", b"RuntimeError")):
                            if b"\x04>" in ack_buf:
                                break
                        if b"[LOOP0] display_ok" in ack_buf:
                            break
                    time.sleep(0.03)
                ack_text = ack_buf.decode("utf-8", errors="replace")
                print(f"[COM9 BOOT ACK len={len(ack_buf)}]\n{ack_text}", flush=True)
                if ("\x04>" in ack_text) and any(tok in ack_text for tok in ("Traceback", "SyntaxError", "MemoryError", "RuntimeError")):
                    ser.write(b"\x02")
                    ser.close()
                    err_lines = [ln.strip() for ln in ack_text.splitlines() if ln.strip() and not ln.strip().startswith("OK")]
                    err_line = err_lines[-1] if err_lines else "脚本启动异常"
                    return {"ok": False, "message": f"板端启动失败: {err_line}"}
                boot_lines = [ln.strip() for ln in ack_text.splitlines() if ln.strip() and not ln.strip().startswith("OK")]
                boot_summary = boot_lines[-1][:80] if boot_lines else f"已在 {port} ({used_baud} bps) 启动，等待首帧..."
                ser.timeout = 0.08
            except Exception as e:
                try:
                    ser.close()
                except Exception:
                    pass
                return {"ok": False, "message": f"下发板端脚本失败: {e}"}

            self.ser = ser
            self.port = port
            self.baudrate = used_baud
            self.running = True
            self._tx_queue = []
            self.rx_count = 0
            self.preview_count = 0
            self.error = ""
            self.last_msg = boot_summary
            self.thread = threading.Thread(target=self._reader_loop, daemon=True)
            self.thread.start()
            return {"ok": True, "message": f"已连接 {port} 并启动板端质检（{boot_summary}）", "running": True}

    def _reader_loop(self):
        buf = ""
        consec_err = 0
        while True:
            tx_batch = []
            with self.lock:
                if not self.running:
                    break
                ser = self.ser
                if ser is not None and self._tx_queue:
                    tx_batch = self._tx_queue[:]
                    self._tx_queue.clear()
            try:
                if ser is None or not getattr(ser, "is_open", True):
                    raise OSError("Serial port is not open")
                for pkt in tx_batch:
                    ser.write(pkt)
                chunk = ser.read(4096)
                consec_err = 0
                if chunk:
                    buf += chunk.decode("utf-8", errors="replace")
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if "__PC_ARCHIVE__:" in line and "__IMG_B64__:" in line and "__END__" in line:
                            self._handle_archive_line(line)
                        elif "__PC_PREVIEW__:" in line and "__END__" in line:
                            pv = line.split("__PC_PREVIEW__:", 1)[1].split("__END__", 1)[0].strip()
                            if pv:
                                with self.lock:
                                    self.preview_b64 = pv
                                    self.preview_ts = time.time()
                                    self.preview_count += 1
                        elif line:
                            if line.startswith("OK"):
                                line = line[2:].strip()
                            if line:
                                with self.lock:
                                    self.last_msg = line[:80]
            except Exception as e:
                consec_err += 1
                err_s = str(e)
                recoverable = any(
                    tok in err_s
                    for tok in ("ClearCommError", "不识别此命令", "OSError", "PermissionError", "FileNotFoundError", "not open")
                )
                if recoverable and consec_err <= 12:
                    print(f"[COM9 RECOVER {consec_err}/12] {err_s} -> reopening {self.port}", flush=True)
                    try:
                        if ser is not None:
                            ser.close()
                    except Exception:
                        pass
                    with self.lock:
                        if self.ser is ser:
                            self.ser = None
                    time.sleep(0.25)
                    try:
                        import serial as _serial
                        new_ser = _serial.Serial(self.port, self.baudrate, timeout=0.08, write_timeout=3.0, dsrdtr=False, rtscts=False)
                        with self.lock:
                            if not self.running:
                                new_ser.close()
                                break
                            self.ser = new_ser
                        continue
                    except Exception as re_err:
                        print(f"[COM9 REOPEN FAIL] {re_err}", flush=True)
                        time.sleep(0.25)
                        continue
                print(f"[COM9 READER ERR] {e}", flush=True)
                with self.lock:
                    self.error = str(e)
                    self.running = False
                break

    def _handle_archive_line(self, line):
        try:
            payload_part = line.split("__PC_ARCHIVE__:", 1)[1]
            meta_str, rest = payload_part.split("__IMG_B64__:", 1)
            b64_str = rest.split("__END__", 1)[0].strip()
            meta = json.loads(meta_str)
            data_url = f"data:image/jpeg;base64,{b64_str}" if b64_str else ""
            append_archive_record({
                "status": meta.get("status", "NG"),
                "reason": meta.get("reason", ""),
                "area": meta.get("area", 0),
                "perim": meta.get("perim", 0),
                "circularity": meta.get("circularity", 0),
                "aspect": meta.get("aspect", 0),
                "seg_cnt": meta.get("seg_cnt", 0),
                "defects": meta.get("defects", 0),
                "cycle_ms": meta.get("cycle_ms", 0),
                "image_data_url": data_url,
                "source": "k230d",
                "pose_dx": meta.get("pose_dx", 0),
                "pose_dy": meta.get("pose_dy", 0),
                "pose_deg": meta.get("pose_deg", 0.0),
                "ai_label": meta.get("ai_label", "GEO_ONLY"),
                "ai_conf": meta.get("ai_conf", 0.0),
                "ai_subtype": meta.get("ai_subtype", ""),
                "anomaly_score": meta.get("anomaly_score", 0.0),
                "ai_mode": meta.get("ai_mode", "tritask"),
                "ai_heatmap_shape": meta.get("ai_heatmap_shape", []),
                "ai_heatmap_b64": meta.get("ai_heatmap_b64", ""),
                "straightness": meta.get("straightness", 0.0),
            })
            with self.lock:
                self.rx_count += 1
                self.last_msg = f"已接收 {meta.get('part_code')} ({meta.get('status')} · {meta.get('reason')})"
        except Exception as e:
            with self.lock:
                self.error = f"解析回传帧失败: {e}"

    def stop(self):
        with self.lock:
            self.running = False
            ser = self.ser
            th = self.thread
            self.ser = None
            self.thread = None
            self._tx_queue.clear()
        if th is not None and th.is_alive():
            th.join(timeout=1.5)
        if ser is not None:
            try:
                ser.write(b"\r\x03\x03\r")
                t_s = time.time()
                buf_s = b""
                while time.time() - t_s < 1.0:
                    n = ser.in_waiting
                    if n:
                        buf_s += ser.read(n)
                        if b">>>" in buf_s:
                            break
                    time.sleep(0.03)
                ser.read_all()
                ser.write(b"\x02")
                t_b = time.time()
                buf_b = b""
                while time.time() - t_b < 0.8:
                    n = ser.in_waiting
                    if n:
                        buf_b += ser.read(n)
                        if b">>>" in buf_b:
                            break
                    time.sleep(0.02)
            except Exception:
                pass
            finally:
                try:
                    ser.close()
                except Exception:
                    pass
        with self.lock:
            self.last_msg = "已断开实时接收"
        return {"ok": True, "message": "已停止板端质检并释放串口", "running": False}


STREAM_RECEIVER = BoardStreamReceiver()


def get_lan_info(port=8090):
    """发现本机真实局域网 / ZeroTier / 回环 IPv4 地址（智能过滤 Clash/VMware/Hyper-V 虚拟网卡）。"""
    import subprocess

    entries = []
    seen = set()

    def _classify(ip, adapter_name=""):
        low = adapter_name.lower()
        if ip.startswith("127.") or ip.startswith("169.254.") or ip.startswith("198.18.") or ip.startswith("198.19.") or ip == "0.0.0.0":
            return None
        if any(k in low for k in ("meta", "clash", "tailscale", "vmware", "vmnet", "virtualbox", "vethernet", "hyper-v", "wsl", "loopback")):
            return None
        if ip.startswith("10.49.") or "zerotier" in low:
            return (1, "vpn", "异地组网 / ZeroTier", ip)
        if any(k in low for k in ("wlan", "wi-fi", "wifi", "wireless", "以太网", "ethernet")):
            return (0, "lan", "校园网 / Wi-Fi 局域网", ip)
        if ip.startswith("192.168.") or ip.startswith("10."):
            return (0, "lan", "校园网 / Wi-Fi 局域网", ip)
        return (2, "vnet", "其他网络接口", ip)

    # Windows 下优先通过 ipconfig 解析精确网卡名称，彻底避开 VMware VMnet / Clash Meta 虚拟地址
    if os.name == "nt":
        try:
            out = subprocess.check_output(["ipconfig"], timeout=3, stderr=subprocess.DEVNULL)
            text = ""
            for enc in ("utf-8", "gbk", "cp936", "latin1"):
                try:
                    text = out.decode(enc)
                    break
                except Exception:
                    pass
            cur_adapter = ""
            for line in text.splitlines():
                s = line.strip()
                if line and not line[0].isspace() and s.endswith(":"):
                    cur_adapter = s[:-1]
                elif ("IPv4" in s or "IP Address" in s) and ":" in s:
                    ip = s.split(":", 1)[1].strip().split("(")[0].strip()
                    item = _classify(ip, cur_adapter)
                    if item and ip not in seen:
                        seen.add(ip)
                        entries.append(item)
        except Exception:
            pass

    if not entries:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                item = _classify(ip, "")
                if item and ip not in seen:
                    seen.add(ip)
                    entries.append(item)
        except Exception:
            pass

    entries.sort(key=lambda t: t[0])
    urls = [{"label": lbl, "kind": kind, "ip": ip, "url": f"http://{ip}:{port}"} for _, kind, lbl, ip in entries]
    primary_url = urls[0]["url"] if urls else f"http://127.0.0.1:{port}"
    urls.append({"label": "本机回环", "kind": "local", "ip": "127.0.0.1", "url": f"http://127.0.0.1:{port}"})

    return {
        "ok": True,
        "port": port,
        "hostname": socket.gethostname(),
        "primary_url": primary_url,
        "urls": urls,
        "firewall_hint": "若手机端浏览器访问超时，请在 Windows 防火墙高级设置中放行 TCP 8090 入站规则。",
    }


class ShowcaseHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def translate_path(self, path):
        parsed = urlparse(path).path
        if parsed.startswith("/qc_images/"):
            fname = os.path.basename(parsed[len("/qc_images/"):])
            return os.path.join(IMAGES_DIR, fname)
        rel = parsed.lstrip("/") or "index.html"
        static_root = DIST_DIR if os.path.isfile(os.path.join(DIST_DIR, "index.html")) else BASE_DIR
        target = os.path.join(static_root, rel)
        if parsed.startswith("/ort/") and not os.path.isfile(target):
            ort_fallback = os.path.join(
                BASE_DIR, "frontend", "node_modules", "onnxruntime-web", "dist", os.path.basename(parsed)
            )
            if os.path.isfile(ort_fallback):
                return ort_fallback
        return target

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _handle_websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self.send_error(400, "Missing Sec-WebSocket-Key")
            return
        accept = base64.b64encode(hashlib.sha1((key.strip() + WS_MAGIC).encode("utf-8")).digest()).decode("ascii")
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()

        conn = self.connection
        conn.settimeout(60.0)
        WS_HUB.add(conn)
        try:
            WS_HUB.send_json(conn, build_ws_snapshot("connected"))
            while True:
                try:
                    hdr = conn.recv(2)
                except TimeoutError:
                    # 发送 ping 心跳保活
                    conn.sendall(WS_HUB.encode_frame(b"ping", opcode=0x9))
                    continue
                if not hdr or len(hdr) < 2:
                    break
                opcode = hdr[0] & 0x0F
                masked = (hdr[1] & 0x80) != 0
                plen = hdr[1] & 0x7F
                if plen == 126:
                    ext = conn.recv(2)
                    if len(ext) < 2:
                        break
                    plen = struct.unpack("!H", ext)[0]
                elif plen == 127:
                    ext = conn.recv(8)
                    if len(ext) < 8:
                        break
                    plen = struct.unpack("!Q", ext)[0]
                mask_key = conn.recv(4) if masked else b""
                payload = bytearray()
                while len(payload) < plen:
                    chunk = conn.recv(plen - len(payload))
                    if not chunk:
                        break
                    payload.extend(chunk)
                if masked and len(mask_key) == 4:
                    for i in range(len(payload)):
                        payload[i] ^= mask_key[i % 4]

                if opcode == 0x8:  # Close
                    break
                if opcode == 0x9:  # Ping -> Pong
                    conn.sendall(WS_HUB.encode_frame(bytes(payload), opcode=0xA))
                elif opcode == 0x1:  # Text
                    try:
                        msg = json.loads(payload.decode("utf-8"))
                        if isinstance(msg, dict) and msg.get("type") == "ping":
                            WS_HUB.send_json(conn, {"type": "pong", "ts": time.time()})
                        elif isinstance(msg, dict) and msg.get("type") == "sync":
                            WS_HUB.send_json(conn, build_ws_snapshot("sync"))
                    except Exception:
                        pass
        except OSError:
            pass
        finally:
            WS_HUB.remove(conn)

    def do_GET(self):
        parsed = urlparse(self.path).path
        if parsed == "/ws":
            return self._handle_websocket()

        if parsed == "/api/records":
            records = read_records()
            return self._send_json({"ok": True, "records": records})

        if parsed == "/api/lan-info":
            return self._send_json(get_lan_info(port=8090))

        if parsed == "/api/stream-status":
            return self._send_json(STREAM_RECEIVER.get_status())

        if parsed == "/api/ports":
            ports = []
            try:
                from serial.tools import list_ports
                for p in sorted(list_ports.comports(), key=lambda x: x.device):
                    ports.append({"device": p.device, "description": p.description or p.device})
            except Exception:
                ports = []
            if not ports:
                ports = [{"device": "COM9", "description": "默认串口 (COM9)"}]
            return self._send_json({"ok": True, "ports": ports})

        if parsed == "/api/preview":
            return self._send_json(STREAM_RECEIVER.get_preview())

        if parsed == "/api/board-code":
            code = ""
            if os.path.exists(BOARD_CODE_PATH):
                with open(BOARD_CODE_PATH, "r", encoding="utf-8") as f:
                    code = f.read()
            return self._send_json({"ok": True, "path": BOARD_CODE_PATH, "code": code})

        if parsed == "/api/model-info":
            report = None
            if os.path.exists(MODEL_REPORT_PATH):
                try:
                    with open(MODEL_REPORT_PATH, "r", encoding="utf-8") as f:
                        report = json.load(f)
                except Exception:
                    report = None
            kmodel_exists = os.path.exists(KMODEL_PATH)
            kmodel_size_kb = round(os.path.getsize(KMODEL_PATH) / 1024.0, 2) if kmodel_exists else 0.0
            kmodel_dir = os.path.dirname(KMODEL_PATH)
            kmodels = []
            if os.path.isdir(kmodel_dir):
                for fn in sorted(os.listdir(kmodel_dir)):
                    if fn.endswith(".kmodel"):
                        fp = os.path.join(kmodel_dir, fn)
                        kmodels.append({"file": fn, "size_kb": round(os.path.getsize(fp) / 1024.0, 2)})
            return self._send_json({
                "ok": True,
                "available": bool(report),
                "kmodel_exists": kmodel_exists,
                "kmodel_size_kb": kmodel_size_kb,
                "kmodel_path": KMODEL_PATH,
                "kmodels": kmodels,
                "report": report,
            })

        if parsed == "/api/export-csv":
            ensure_storage()
            with open(CSV_PATH, "rb") as f:
                data = f.read()
            if not data.startswith(b"\xef\xbb\xbf"):
                data = b"\xef\xbb\xbf" + data
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="k230d_qc_log.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.startswith("/qc_images/"):
            fpath = self.translate_path(self.path)
            if not os.path.isfile(fpath):
                self.send_error(404, "Image not found")
                return
            ctype, _ = mimetypes.guess_type(fpath)
            with open(fpath, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            payload = {}

        if parsed == "/api/archive":
            record = append_archive_record(payload)
            broadcast_ws_state("archive")
            return self._send_json({"ok": True, "record": record})

        if parsed == "/api/sync-board":
            port = payload.get("port", "COM9")
            result = sync_from_k230d_board(port)
            broadcast_ws_state("sync-board")
            return self._send_json(result)

        if parsed == "/api/stream-start":
            port = payload.get("port", "COM9")
            res = STREAM_RECEIVER.start(port)
            broadcast_ws_state("stream-start")
            return self._send_json(res)

        if parsed == "/api/stream-stop":
            res = STREAM_RECEIVER.stop()
            broadcast_ws_state("stream-stop")
            return self._send_json(res)

        if parsed == "/api/remote-cmd":
            cmd = str(payload.get("cmd", "")).strip()
            return self._send_json(STREAM_RECEIVER.send_cmd(cmd))

        if parsed == "/api/review-record":
            res = update_record_human_label(payload.get("seq_id"), payload.get("human_label", ""))
            if res.get("ok"):
                broadcast_ws_state("review-record")
            return self._send_json(res, status=200 if res.get("ok") else 400)

        if parsed == "/api/export-dataset":
            include_unrev = bool(payload.get("include_unreviewed_real", True))
            return self._send_json(export_custom_dataset(include_unreviewed_real=include_unrev))

        if parsed == "/api/reset-demo":
            with ARCHIVE_LOCK:
                for fn in os.listdir(IMAGES_DIR):
                    try:
                        os.remove(os.path.join(IMAGES_DIR, fn))
                    except OSError:
                        pass
                seed_initial_demo_data()
            records = read_records()
            broadcast_ws_state("reset-demo")
            return self._send_json({"ok": True, "records": records})

        if parsed == "/api/clear-all":
            with ARCHIVE_LOCK:
                for fn in os.listdir(IMAGES_DIR):
                    try:
                        os.remove(os.path.join(IMAGES_DIR, fn))
                    except OSError:
                        pass
                with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow(CSV_HEADERS)
            with STREAM_RECEIVER.lock:
                STREAM_RECEIVER.rx_count = 0
            broadcast_ws_state("clear-all")
            return self._send_json({"ok": True, "records": []})

        self._send_json({"ok": False, "message": "Unknown endpoint"}, status=404)

    def log_message(self, fmt, *args):
        pass


def _ws_stream_broadcaster():
    """串口在线时，主动通过 WebSocket 推送实时预览帧与台账状态。"""
    last_rx = -1
    last_preview_ts = 0.0
    while True:
        time.sleep(0.15)
        st = STREAM_RECEIVER.get_status()
        if not st.get("running"):
            last_rx = -1
            last_preview_ts = 0.0
            continue
        rx = st.get("rx_count", 0)
        pv = STREAM_RECEIVER.get_preview()
        pv_ts = float(pv.get("ts", 0) or 0)
        if rx != last_rx:
            last_rx = rx
            last_preview_ts = pv_ts
            broadcast_ws_state("stream-frame")
        elif pv_ts > 0 and pv_ts != last_preview_ts:
            last_preview_ts = pv_ts
            WS_HUB.broadcast({
                "type": "snapshot",
                "event": "preview",
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "stream_status": st,
                "preview": pv,
            })


def main():
    ensure_storage()
    threading.Thread(target=_ws_stream_broadcaster, daemon=True).start()
    host = "0.0.0.0"
    port = 8090
    server = ThreadingHTTPServer((host, port), ShowcaseHandler)
    print(f"K230D 质检仪展示网站已启动: http://127.0.0.1:{port} (WebSocket ws://127.0.0.1:{port}/ws)")
    server.serve_forever()


if __name__ == "__main__":
    main()
