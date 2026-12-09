#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNK230D v5.0 本机全栈自动化测试套件 (Layer 1 固件算子/协议回环 + Layer 2 REST/WS/3D侧车 + Layer 3 闭环微调)
所有测试均在本机真实执行并将精确耗时、断言与终端摘要写入 local_test_results.json。
"""

import ast
import base64
import binascii
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import py_compile
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import types
import urllib.error
import urllib.request

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REPORT_DIR = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:8090"


def record_case(results: list, tc_id: str, layer: str, name: str, t0: float, passed: bool, detail: str, metrics=None):
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    item = {
        "id": tc_id,
        "layer": layer,
        "name": name,
        "passed": bool(passed),
        "elapsed_ms": elapsed_ms,
        "detail": detail,
        "metrics": metrics or {},
    }
    results.append(item)
    tag = "PASS" if passed else "FAIL"
    print(f"[{tag}] {tc_id} ({elapsed_ms:6.2f} ms) | {name} -> {detail}", flush=True)
    return item


# ==============================================================================
# Layer 1: 板端固件静态审计、核心算子单测与串口帧回环
# ==============================================================================
def run_layer1_firmware_tests(results: list):
    # TC-FW-01: Syntax & AST Memory-Safety Audit
    t0 = time.perf_counter()
    targets = [
        PROJECT_ROOT / "case2_part_inspector.py",
        PROJECT_ROOT / "web_showcase" / "server.py",
        PROJECT_ROOT / "k230d_ai" / "calibrate_uni16_thresholds.py",
        PROJECT_ROOT / "k230d_ai" / "export_3d_viz_data.py",
        PROJECT_ROOT / "k230d_ai" / "finetune_custom.py",
        PROJECT_ROOT / "docs" / "manual" / "generate_figures.py",
    ]
    for fp in targets:
        py_compile.compile(str(fp), doraise=True)

    fw_src = (PROJECT_ROOT / "case2_part_inspector.py").read_text(encoding="utf-8")
    tree = ast.parse(fw_src)
    classes = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
    required_classes = {"HybridSafeArchive", "PLCTrigger", "KPUHybridClassifier"}
    assert required_classes.issubset(classes), f"Missing classes: {required_classes - classes}"
    assert "shrink_memory_pool" in fw_src and "gc.collect()" in fw_src, "Missing KPU/GC deterministic cleanup"
    fw_lines = len(fw_src.splitlines())
    record_case(
        results,
        "TC-FW-01",
        "Layer 1: 端侧固件与静态审计",
        "核心 Python/MicroPython 源码编译与 AST 内存安全审计",
        t0,
        True,
        f"{len(targets)} 个核心模块 py_compile 零错误；板端源码 {fw_lines} 行，含 HybridSafeArchive 与确定性 GC 保护",
        {"compiled_files": len(targets), "firmware_lines": fw_lines},
    )

    # TC-FW-02: Mock CanMV Hardware & Unit-Test KPUHybridClassifier + PLCTrigger
    t0 = time.perf_counter()
    saved_modules = {}
    mock_names = [
        "ujson", "ubinascii", "uselect", "machine",
        "media", "media.sensor", "media.display", "media.media",
        "image", "ulab", "nncase_runtime",
    ]
    for mn in mock_names:
        saved_modules[mn] = sys.modules.get(mn)

    try:
        sys.modules["ujson"] = json
        ub = types.ModuleType("ubinascii")
        ub.b2a_base64 = binascii.b2a_base64
        sys.modules["ubinascii"] = ub
        sys.modules["uselect"] = None

        mach = types.ModuleType("machine")

        class DummyPin:
            IN = 0
            OUT = 1
            PULL_UP = 1
            PULL_DOWN = 2
            PULL_NONE = 0

            def __init__(self, pin_num, mode=0, pull=0, drive=0):
                self.pin_num = pin_num
                self.val = 0

            def value(self, v=None):
                if v is not None:
                    self.val = int(v)
                return self.val

        class DummyFPIOA:
            GPIO42 = 42
            GPIO43 = 43
            GPIO44 = 44

            def set_function(self, pin, func):
                pass

        mach.Pin = DummyPin
        mach.PWM = object
        mach.FPIOA = DummyFPIOA
        mach.Timer = object
        sys.modules["machine"] = mach

        for mname in ("media", "media.sensor", "media.display", "media.media", "image"):
            mod = types.ModuleType(mname)
            mod.CAM_CHN_ID_0 = 0
            mod.CAM_CHN_ID_1 = 1
            sys.modules[mname] = mod

        import numpy as np
        ulab_mod = types.ModuleType("ulab")
        ulab_mod.numpy = np
        sys.modules["ulab"] = ulab_mod
        nn_mod = types.ModuleType("nncase_runtime")
        nn_mod.kpu = lambda: None
        nn_mod.ai2d = lambda: None
        nn_mod.shrink_memory_pool = lambda: None
        sys.modules["nncase_runtime"] = nn_mod

        fake_clock = [1000]
        time.ticks_ms = lambda: fake_clock[0]
        time.ticks_add = lambda a, b: a + b
        time.ticks_diff = lambda a, b: a - b

        if str(PROJECT_ROOT) not in sys.path:
            sys.path.insert(0, str(PROJECT_ROOT))
        c2 = importlib.import_module("case2_part_inspector")

        clf = object.__new__(c2.KPUHybridClassifier)
        clf.np = np
        grid28 = np.linspace(-0.2, 1.2, 28 * 28, dtype=np.float32).reshape(28, 28)
        b64_28 = clf._encode_heatmap_b64(grid28, 28, 28)
        raw_28 = base64.b64decode(b64_28)
        assert len(raw_28) == 784, f"Expected 784 bytes, got {len(raw_28)}"
        assert raw_28[0] == 0 and raw_28[-1] == 255, "Clamping [0,255] failed"

        grid14 = np.full((14, 14), 0.5, dtype=np.float32)
        b64_14 = clf._encode_heatmap_b64(grid14, 14, 14)
        raw_14 = base64.b64decode(b64_14)
        assert len(raw_14) == 196 and abs(raw_14[0] - 128) <= 1

        hot = np.zeros((28, 28), dtype=np.float32)
        hot[10:15, 12:18] = 0.88
        boxes, peak = clf._extract_heat_boxes(hot, (24, 68, 400, 344), 0.45, 28, 28)
        assert len(boxes) == 1 and abs(peak - 0.88) < 1e-5, f"Unexpected boxes={boxes}, peak={peak}"

        plc = c2.PLCTrigger()
        plc.enabled = True
        assert plc.ready, "PLCTrigger failed to init on mocked FPIOA/Pin"
        plc.trigger(is_ok=False)
        assert plc.ng_pin.val == 1 and plc.ok_pin.val == 0
        fake_clock[0] += 40
        plc.update()
        assert plc.ng_pin.val == 1, "Pulse ended too early at 40ms"
        fake_clock[0] += 60
        plc.update()
        assert plc.ng_pin.val == 0 and plc.off_ms == 0, "Pulse failed to auto-release after 100ms"

        record_case(
            results,
            "TC-FW-02",
            "Layer 1: 端侧固件与静态审计",
            "KPU 热图 Base64 量化编码、连通域投影与 PLCTrigger 状态机单测",
            t0,
            True,
            f"28x28->784B ({len(b64_28)} chars) & 14x14->196B 零越界；热区框 {boxes[0]}；GPIO42 脉冲 80ms 非阻塞复位正常",
            {"b64_28_chars": len(b64_28), "decoded_bytes_28": len(raw_28), "heat_box": list(boxes[0])},
        )

        # TC-FW-04: HybridSafeArchive (Online zero-disk + Offline ring-20 + seq persistence + EIO breaker)
        t_arch = time.perf_counter()
        tmp_sd = Path(tempfile.mkdtemp(prefix="k230d_sd_ring_"))
        try:
            class DummyImg:
                def mean_pooled(self, dx, dy):
                    return self

                def compressed(self, quality=45):
                    return b"\xff\xd8\xff\xe0DUMMYJPG\xff\xd9"

            dummy_metrics = {
                "is_ok": True, "area": 31800, "perim": 740, "circularity": 0.73,
                "aspect": 1.27, "seg_cnt": 8, "straightness": 1.2, "defect_cnt": 0, "cycle_ms": 22.0,
            }
            sd_root = str(tmp_sd / "qc_archive")
            # 1) 联机模式：零写盘
            arch_online = c2.HostStreamArchive(start_seq=10, host_connected=True, archive_roots=[sd_root])
            assert arch_online.mode_tag() == "PC_STREAM"
            arch_online.send_record_to_host(DummyImg(), dummy_metrics, "PASS")
            assert len(list((tmp_sd / "qc_archive" / "images").glob("*.jpg"))) == 0

            # 2) 脱机模式：连写 25 次，自动环形保留 20 张 & seq_counter=25 & 重启续号 26
            arch_off = c2.HybridSafeArchive(start_seq=1, host_connected=False, archive_roots=[sd_root])
            assert arch_off.mode_tag() == "SD_RING"
            for _ in range(25):
                arch_off.send_record_to_host(DummyImg(), dummy_metrics, "PASS")
            imgs_left = sorted(p.name for p in (tmp_sd / "qc_archive" / "images").glob("*.jpg"))
            assert len(imgs_left) == 20 and imgs_left[0] == "P00006_OK.jpg" and imgs_left[-1] == "P00025_OK.jpg", f"Ring mismatch: {imgs_left[:3]}"
            assert (tmp_sd / "qc_archive" / "seq_counter.txt").read_text(encoding="utf-8").strip() == "25"

            arch_reboot = c2.HybridSafeArchive(start_seq=1, host_connected=False, archive_roots=[sd_root])
            assert arch_reboot.seq_id == 26, f"Expected reboot seq 26, got {arch_reboot.seq_id}"

            # 3) EIO 磁盘熔断器
            orig_write = arch_reboot._has_free_space
            def fail_evict(*args, **kwargs):
                raise OSError(5, "Input/output error (EIO)")
            arch_reboot._has_free_space = fail_evict
            arch_reboot.send_record_to_host(DummyImg(), dummy_metrics, "PASS")
            arch_reboot._has_free_space = orig_write
            assert arch_reboot.disk_circuit_broken is True and arch_reboot.mode_tag() == "SD_ERR"

            record_case(
                results,
                "TC-FW-04",
                "Layer 1: 端侧固件与静态审计",
                "HybridSafeArchive 双模自适应留证、20张环形淘汰、断电续号与 EIO 熔断器",
                t_arch,
                True,
                f"联机零落盘通过；脱机25连拍环形锁定 {len(imgs_left)} 张(P00006..P00025)；重启续号={arch_reboot.seq_id}；EIO瞬时熔断无崩溃",
                {"ring_kept": len(imgs_left), "reboot_seq_id": arch_reboot.seq_id, "eio_broken": arch_reboot.disk_circuit_broken},
            )
        finally:
            shutil.rmtree(tmp_sd, ignore_errors=True)

        # TC-FW-05: compute_edge_straightness & STRAIGHT_NG
        t_str = time.perf_counter()
        straight_segs = [
            (100, 100, 300, 100),  # top outer
            (104, 110, 296, 110),  # inner chamfer (overlapping along x -> must NOT merge!)
            (300, 100, 300, 240),  # right
            (100, 240, 300, 240),  # bottom
            (100, 100, 100, 240),  # left
        ]
        err_ok = c2.compute_edge_straightness(None, None, straight_segs, div=2)
        tpl_str_meta = {"area": 28000, "perim": 680, "circularity": 0.76, "aspect": 1.43, "seg_cnt": 5, "straightness": err_ok}
        ok_feats = {**tpl_str_meta, "has_part": True, "defect_rects": []}
        st_ok, rsn_ok = c2.evaluate_quality(ok_feats, tpl_str_meta)
        assert err_ok < 2.0 and st_ok and rsn_ok == "PASS", f"Expected flat double-chamfer PASS, got err={err_ok}, {rsn_ok}"

        bent_segs = [
            (100, 100, 195, 100),  # left half of top edge
            (205, 111, 300, 111),  # stepped/bent right half along same axis (+11px normal bow!)
            (300, 100, 300, 240),
            (100, 240, 300, 240),
            (100, 100, 100, 240),
        ]
        err_ng = c2.compute_edge_straightness(None, None, bent_segs, div=2)
        ng_feats = {**ok_feats, "straightness": err_ng}
        st_ng, rsn_ng = c2.evaluate_quality(ng_feats, tpl_str_meta)
        assert err_ng > 8.0 and (not st_ng) and rsn_ng == "STRAIGHT_NG", f"Expected STRAIGHT_NG, got err={err_ng}, {rsn_ng}"
        record_case(
            results,
            "TC-FW-05",
            "Layer 1: 端侧固件与静态审计",
            "物理边缘直线度算子 (find_lines+LSD 抗双倒角误报) 与 STRAIGHT_NG 判定",
            t_str,
            True,
            f"平直双倒角残差={err_ok}px->{rsn_ok}；折弯/啃边残差={err_ng}px->{rsn_ng}",
            {"flat_err_px": err_ok, "bent_err_px": err_ng},
        )
    finally:
        for mn, orig in saved_modules.items():
            if orig is None:
                sys.modules.pop(mn, None)
            else:
                sys.modules[mn] = orig

    # TC-FW-03: Serial Wire-Protocol Loopback into BoardStreamReceiver._handle_archive_line
    t0 = time.perf_counter()
    ws_dir = str(PROJECT_ROOT / "web_showcase")
    if ws_dir not in sys.path:
        sys.path.insert(0, ws_dir)
    import server as srv

    tmp = tempfile.mkdtemp(prefix="k230d_loopback_")
    orig_img_dir, orig_csv = srv.IMAGES_DIR, srv.CSV_PATH
    try:
        srv.IMAGES_DIR = tmp
        srv.CSV_PATH = os.path.join(tmp, "qc_log.csv")
        srv.ensure_storage()

        im_buf = io.BytesIO()
        Image.new("RGB", (64, 48), (40, 90, 180)).save(im_buf, format="JPEG", quality=85)
        img_b64 = base64.b64encode(im_buf.getvalue()).decode("ascii")
        hm_b64 = base64.b64encode(bytes([(i * 7) % 256 for i in range(784)])).decode("ascii")

        meta = {
            "part_code": "P00007",
            "status": "NG",
            "reason": "AI_SCRATCH",
            "area": 29120,
            "perim": 755,
            "circularity": 0.642,
            "aspect": 1.29,
            "seg_cnt": 7,
            "defects": 1,
            "cycle_ms": 42.3,
            "pose_dx": 6,
            "pose_dy": -4,
            "pose_deg": 12.5,
            "ai_label": "AI_NG",
            "ai_conf": 0.996,
            "ai_subtype": "scratch",
            "anomaly_score": 0.945,
            "ai_mode": "tritask",
            "ai_heatmap_shape": [28, 28],
            "ai_heatmap_b64": hm_b64,
        }
        wire_line = f"__PC_ARCHIVE__:{json.dumps(meta)}__IMG_B64__:{img_b64}__END__"
        rx = srv.BoardStreamReceiver()
        rx._handle_archive_line(wire_line)

        recs = srv.read_records()
        latest = [r for r in recs if r["part_code"] == "P00007"][0]
        sc_file = os.path.join(tmp, "P00007_3d.json")
        assert os.path.isfile(sc_file), "Sidecar _3d.json missing after serial loopback"
        assert latest["ai_subtype"] == "scratch" and abs(latest["anomaly_score"] - 0.945) < 1e-4
        assert latest["heatmap_3d_url"] == "/qc_images/P00007_3d.json"

        record_case(
            results,
            "TC-FW-03",
            "Layer 1: 端侧固件与静态审计",
            "串口 __PC_ARCHIVE__ 协议帧解包与 _3d.json 侧车落盘回环",
            t0,
            True,
            f"帧长 {len(wire_line)} B 无损解包 -> {latest['part_code']} ({latest['ai_subtype']}, score={latest['anomaly_score']})",
            {"wire_bytes": len(wire_line), "heatmap_3d_url": latest["heatmap_3d_url"]},
        )
    finally:
        srv.IMAGES_DIR, srv.CSV_PATH = orig_img_dir, orig_csv
        shutil.rmtree(tmp, ignore_errors=True)


# ==============================================================================
# Layer 2: Live HTTP REST API + 3D Sidecar + RFC 6455 WebSocket 集成测试
# ==============================================================================
def http_req(method: str, path: str, payload=None, expect_json=True):
    t0 = time.perf_counter()
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            raw = resp.read()
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            out = json.loads(raw.decode("utf-8")) if expect_json else raw
            return resp.status, out, ms
    except urllib.error.HTTPError as e:
        raw = e.read()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        out = json.loads(raw.decode("utf-8")) if expect_json and raw else raw
        return e.code, out, ms


def ws_mask_frame(text: str, opcode: int = 0x1) -> bytes:
    raw = text.encode("utf-8")
    mask_key = b"\x37\xfa\x21\x3d"
    n = len(raw)
    hdr = bytearray([0x80 | opcode])
    if n < 126:
        hdr.append(0x80 | n)
    elif n < 65536:
        hdr.append(0x80 | 126)
        hdr.extend(struct.pack("!H", n))
    else:
        hdr.append(0x80 | 127)
        hdr.extend(struct.pack("!Q", n))
    hdr.extend(mask_key)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(raw))
    return bytes(hdr) + masked


def ws_recv_frame(sock):
    hdr = sock.recv(2)
    assert len(hdr) == 2, "WS closed early"
    opcode = hdr[0] & 0x0F
    plen = hdr[1] & 0x7F
    if plen == 126:
        plen = struct.unpack("!H", sock.recv(2))[0]
    elif plen == 127:
        plen = struct.unpack("!Q", sock.recv(8))[0]
    buf = bytearray()
    while len(buf) < plen:
        chunk = sock.recv(plen - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return opcode, bytes(buf)


def run_layer2_api_ws_tests(results: list):
    endpoint_latencies = {}

    # TC-API-01: Static WebGL bundle & 3D data JSONs
    t0 = time.perf_counter()
    st_idx, html_raw, ms_idx = http_req("GET", "/", expect_json=False)
    st_emb, emb_obj, ms_emb = http_req("GET", "/embeddings_3d.json", expect_json=True)
    st_hm, hm_obj, ms_hm = http_req("GET", "/sim_heatmaps_3d.json", expect_json=True)
    assert st_idx == 200 and b"<div id=\"app\">" in html_raw
    assert st_emb == 200 and emb_obj["uni16"]["num_points"] == 371
    assert st_hm == 200 and set(hm_obj["items"].keys()) >= {"good", "bent", "color", "flip", "scratch"}
    endpoint_latencies["GET / (index.html)"] = ms_idx
    endpoint_latencies["GET /embeddings_3d.json"] = ms_emb
    endpoint_latencies["GET /sim_heatmaps_3d.json"] = ms_hm
    record_case(
        results,
        "TC-API-01",
        "Layer 2: REST API 与 WebSocket 网关",
        "前端静态构建包与 3D 流形/INT8 热图 JSON 资源校验",
        t0,
        True,
        f"index.html ({ms_idx}ms), embeddings_3d (371 pts, {ms_emb}ms), sim_heatmaps_3d (5 类, {ms_hm}ms)",
        {"ms_index": ms_idx, "ms_embeddings": ms_emb, "ms_heatmaps": ms_hm},
    )

    # TC-API-02: /api/reset-demo & /api/records
    t0 = time.perf_counter()
    st_rst, rst_obj, ms_rst = http_req("POST", "/api/reset-demo", {})
    st_rec, rec_obj, ms_rec = http_req("GET", "/api/records")
    assert st_rst == 200 and rst_obj.get("ok") and len(rec_obj.get("records", [])) == 6
    endpoint_latencies["POST /api/reset-demo"] = ms_rst
    endpoint_latencies["GET /api/records"] = ms_rec
    record_case(
        results,
        "TC-API-02",
        "Layer 2: REST API 与 WebSocket 网关",
        "示范数据初始化 (/api/reset-demo) 与台账读取 (/api/records)",
        t0,
        True,
        f"成功初始化 6 条示范记录 (reset {ms_rst}ms, read {ms_rec}ms)",
        {"records_count": 6, "ms_reset": ms_rst, "ms_records": ms_rec},
    )

    # TC-API-03: /api/model-info & /api/board-code
    t0 = time.perf_counter()
    st_mi, mi_obj, ms_mi = http_req("GET", "/api/model-info")
    st_bc, bc_obj, ms_bc = http_req("GET", "/api/board-code")
    assert st_mi == 200 and mi_obj["available"] and len(mi_obj["kmodels"]) >= 4
    for km in mi_obj["kmodels"]:
        assert km["size_kb"] < 1536.0, f"{km['file']} exceeds 1536 KB"
    assert st_bc == 200 and len(bc_obj.get("code", "").splitlines()) > 1500
    endpoint_latencies["GET /api/model-info"] = ms_mi
    endpoint_latencies["GET /api/board-code"] = ms_bc
    record_case(
        results,
        "TC-API-03",
        "Layer 2: REST API 与 WebSocket 网关",
        "端侧模型实测档案 (/api/model-info) 与板端源码镜像 (/api/board-code)",
        t0,
        True,
        f"检出 {len(mi_obj['kmodels'])} 个 .kmodel 均 <1536KB (model-info {ms_mi}ms, board-code {ms_bc}ms)",
        {"kmodel_count": len(mi_obj["kmodels"]), "ms_model_info": ms_mi, "ms_board_code": ms_bc},
    )

    # TC-API-04: /api/archive with PNG + 28x28 3D heatmap sidecar
    t0 = time.perf_counter()
    buf = io.BytesIO()
    Image.new("RGB", (160, 120), (35, 85, 175)).save(buf, format="PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    hm_b64 = base64.b64encode(bytes([(i * 11) % 256 for i in range(784)])).decode("ascii")
    st_ar, ar_obj, ms_ar = http_req(
        "POST",
        "/api/archive",
        {
            "status": "NG",
            "reason": "DEFECT_LOC",
            "area": 28400,
            "perim": 780,
            "circularity": 0.587,
            "aspect": 1.31,
            "seg_cnt": 6,
            "defects": 1,
            "cycle_ms": 21.8,
            "ai_label": "AI_NG",
            "ai_conf": 0.994,
            "ai_subtype": "scratch",
            "anomaly_score": 0.91,
            "ai_heatmap_shape": [28, 28],
            "ai_heatmap_b64": hm_b64,
            "image_data_url": data_url,
        },
    )
    assert st_ar == 200 and ar_obj.get("ok")
    rec7 = ar_obj["record"]
    sc_url = rec7["heatmap_3d_url"]
    assert sc_url == f"/qc_images/{rec7['part_code']}_3d.json"
    st_sc, sc_obj, ms_sc = http_req("GET", sc_url)
    assert st_sc == 200 and sc_obj["shape"] == [28, 28] and sc_obj["b64"] == hm_b64
    endpoint_latencies["POST /api/archive (+3D)"] = ms_ar
    endpoint_latencies["GET /qc_images/*_3d.json"] = ms_sc
    record_case(
        results,
        "TC-API-04",
        "Layer 2: REST API 与 WebSocket 网关",
        "编号存档 (/api/archive) 与 28x28 _3d.json 侧车热图读写",
        t0,
        True,
        f"生成 {rec7['part_code']} 并验证 {sc_url} 200 OK (archive {ms_ar}ms, sidecar {ms_sc}ms)",
        {"part_code": rec7["part_code"], "ms_archive": ms_ar, "ms_sidecar": ms_sc},
    )

    # TC-API-05: /api/review-record & /api/export-csv (UTF-8 BOM)
    t0 = time.perf_counter()
    st_rv, rv_obj, ms_rv = http_req("POST", "/api/review-record", {"seq_id": rec7["seq_id"], "human_label": "NG"})
    st_csv, csv_raw, ms_csv = http_req("GET", "/api/export-csv", expect_json=False)
    assert st_rv == 200 and rv_obj.get("ok")
    assert st_csv == 200 and csv_raw.startswith(b"\xef\xbb\xbf") and b"human_label" in csv_raw
    endpoint_latencies["POST /api/review-record"] = ms_rv
    endpoint_latencies["GET /api/export-csv"] = ms_csv
    record_case(
        results,
        "TC-API-05",
        "Layer 2: REST API 与 WebSocket 网关",
        "人工复核持久化 (/api/review-record) 与 UTF-8 BOM CSV 导出",
        t0,
        True,
        f"seq_id={rec7['seq_id']} 标NG 持久化成功，CSV 含 BOM 头 ({len(csv_raw)} B, {ms_csv}ms)",
        {"csv_bytes": len(csv_raw), "ms_review": ms_rv, "ms_csv": ms_csv},
    )

    # TC-API-06: /api/export-dataset
    t0 = time.perf_counter()
    st_ed, ed_obj, ms_ed = http_req("POST", "/api/export-dataset", {"include_unreviewed_real": True})
    assert st_ed == 200 and ed_obj.get("ok")
    endpoint_latencies["POST /api/export-dataset"] = ms_ed
    record_case(
        results,
        "TC-API-06",
        "Layer 2: REST API 与 WebSocket 网关",
        "画廊复核样本导出真机微调目录 (/api/export-dataset)",
        t0,
        True,
        f"{ed_obj.get('message', '导出成功')} ({ms_ed}ms)",
        {"good_count": ed_obj.get("good_count", 0), "ng_count": ed_obj.get("ng_count", 0), "ms_export": ms_ed},
    )

    # TC-API-07: Offline Hardware Guards (/api/ports, /api/remote-cmd, /api/stream-start COM99)
    t0 = time.perf_counter()
    st_pt, pt_obj, ms_pt = http_req("GET", "/api/ports")
    st_cmd, cmd_obj, ms_cmd = http_req("POST", "/api/remote-cmd", {"cmd": "CMD:MODEL:uni16"})
    st_ss, ss_obj, ms_ss = http_req("POST", "/api/stream-start", {"port": "COM99"})
    assert st_pt == 200 and pt_obj.get("ok")
    assert st_cmd == 200 and cmd_obj.get("ok") is False
    assert st_ss == 200 and ss_obj.get("ok") is False
    endpoint_latencies["GET /api/ports"] = ms_pt
    endpoint_latencies["POST /api/remote-cmd"] = ms_cmd
    record_case(
        results,
        "TC-API-07",
        "Layer 2: REST API 与 WebSocket 网关",
        "未连接硬件时串口枚举、远程指令拦截与无效 COM99 容错保护",
        t0,
        True,
        f"枚举 {len(pt_obj['ports'])} 个串口；离线指令与 COM99 均安全返回 ok=False 提示无崩溃",
        {"detected_ports": [p["device"] for p in pt_obj["ports"]], "ms_ports": ms_pt},
    )

    # TC-API-08: LAN discovery (/api/lan-info) + Web AI ONNX & WASM runtime static serving
    t0 = time.perf_counter()
    st_lan, lan_obj, ms_lan = http_req("GET", "/api/lan-info")
    st_onnx, onnx_raw, ms_onnx = http_req("GET", "/models/part_cls_tritask.onnx", expect_json=False)
    st_wasm, wasm_raw, ms_wasm = http_req("GET", "/ort/ort-wasm-simd-threaded.wasm", expect_json=False)
    assert st_lan == 200 and lan_obj.get("ok") and len(lan_obj.get("urls", [])) >= 1
    assert st_onnx == 200 and len(onnx_raw) > 2_000_000
    assert st_wasm == 200 and wasm_raw[:4] == b"\x00asm"
    endpoint_latencies["GET /api/lan-info"] = ms_lan
    endpoint_latencies["GET /models/*.onnx"] = ms_onnx
    endpoint_latencies["GET /ort/*.wasm"] = ms_wasm
    record_case(
        results,
        "TC-API-08",
        "Layer 2: REST API 与 WebSocket 网关",
        "局域网地址发现 (/api/lan-info) 与浏览器 ONNX/WASM 静态托管",
        t0,
        True,
        f"首选地址 {lan_obj.get('primary_url')} ({ms_lan}ms)；ONNX={len(onnx_raw)/1024:.1f}KB, WASM={len(wasm_raw)/1048576:.2f}MB (0x00asm)",
        {"primary_url": lan_obj.get("primary_url"), "urls_count": len(lan_obj.get("urls", [])), "onnx_bytes": len(onnx_raw), "wasm_bytes": len(wasm_raw)},
    )

    # TC-WS-01: RFC 6455 WebSocket Handshake, Ping/Pong & Live Broadcast Push
    t0 = time.perf_counter()
    ws_key = base64.b64encode(b"k230d-ws-test-16").decode("ascii")
    expected_accept = base64.b64encode(
        hashlib.sha1((ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
    ).decode("ascii")

    sock = socket.create_connection(("127.0.0.1", 8090), timeout=5.0)
    try:
        req_str = (
            "GET /ws HTTP/1.1\r\n"
            "Host: 127.0.0.1:8090\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req_str.encode("ascii"))
        resp_hdr = b""
        while b"\r\n\r\n" not in resp_hdr:
            resp_hdr += sock.recv(1024)
        hdr_part, leftover = resp_hdr.split(b"\r\n\r\n", 1)
        hdr_text = hdr_part.decode("latin1")
        assert "101 Switching Protocols" in hdr_text and expected_accept in hdr_text

        class SockBuf:
            def __init__(self, s, init_bytes):
                self.s = s
                self.b = bytearray(init_bytes)

            def recv(self, n):
                while len(self.b) < n:
                    chunk = self.s.recv(4096)
                    if not chunk:
                        break
                    self.b.extend(chunk)
                out = bytes(self.b[:n])
                del self.b[:n]
                return out

        sb = SockBuf(sock, leftover)
        op1, pay1 = ws_recv_frame(sb)
        snap1 = json.loads(pay1.decode("utf-8"))
        assert op1 == 1 and snap1.get("type") == "snapshot" and snap1.get("event") == "connected"

        t_ping = time.perf_counter()
        sock.sendall(ws_mask_frame(json.dumps({"type": "ping"})))
        op2, pay2 = ws_recv_frame(sb)
        ping_ms = round((time.perf_counter() - t_ping) * 1000.0, 2)
        pong = json.loads(pay2.decode("utf-8"))
        assert op2 == 1 and pong.get("type") == "pong"

        st_r2, _, _ = http_req("POST", "/api/reset-demo", {})
        assert st_r2 == 200
        op3, pay3 = ws_recv_frame(sb)
        snap3 = json.loads(pay3.decode("utf-8"))
        assert op3 == 1 and snap3.get("event") == "reset-demo" and len(snap3.get("records", [])) == 6

        sock.sendall(ws_mask_frame("", opcode=0x8))
        endpoint_latencies["WS /ws (ping-pong)"] = ping_ms
        record_case(
            results,
            "TC-WS-01",
            "Layer 2: REST API 与 WebSocket 网关",
            "RFC 6455 WebSocket 握手、心跳 Ping/Pong 与台账变更实时推送",
            t0,
            True,
            f"101 握手与 SHA1 Accept 校验通过；Ping-Pong 往返 {ping_ms}ms；实时捕获 reset-demo 广播帧",
            {"ping_pong_ms": ping_ms, "broadcast_records": len(snap3["records"])},
        )
    finally:
        sock.close()
        custom_ds = PROJECT_ROOT / "datasets" / "custom_board"
        if custom_ds.exists():
            shutil.rmtree(custom_ds, ignore_errors=True)

    return endpoint_latencies


# ==============================================================================
# Layer 3: 真机闭环增量微调 (finetune_custom.py) 冒烟与 ONNX 张量校验
# ==============================================================================
def run_layer3_finetune_test(results: list):
    t0 = time.perf_counter()
    tmp_root = Path(tempfile.mkdtemp(prefix="k230d_ft_smoke_"))
    try:
        good_dir = tmp_root / "data" / "good"
        ng_dir = tmp_root / "data" / "ng"
        out_dir = tmp_root / "out"
        good_dir.mkdir(parents=True)
        ng_dir.mkdir(parents=True)

        mv_dir = PROJECT_ROOT / "dataset_samples" / "mvtec_metal_nut"
        ds_dir = PROJECT_ROOT / "dataset_samples"
        for fn in ("mvtec_ok_01.png", "mvtec_ok_02.png", "mvtec_ok_03.png", "mvtec_ok_04.png"):
            shutil.copy2(mv_dir / fn, good_dir / fn)
        for fn in ("01_ok_normal.png", "02_ok_normal_j1.png"):
            shutil.copy2(ds_dir / fn, good_dir / fn)
        for fn in (
            "mvtec_ng_scratch_01.png", "mvtec_ng_scratch_02.png",
            "mvtec_ng_bent_01.png", "mvtec_ng_bent_02.png",
            "mvtec_ng_color_01.png", "mvtec_ng_color_02.png",
        ):
            shutil.copy2(mv_dir / fn, ng_dir / fn)

        cmd = [
            "uv", "run", "--offline", "--python", "3.10",
            "--with", "torch", "--with", "torchvision",
            "--with", "onnx", "--with", "onnxruntime", "--with", "protobuf<7.37",
            "--with", "numpy==1.26.4", "--with", "pillow",
            "python", str(PROJECT_ROOT / "k230d_ai" / "finetune_custom.py"),
            "--data-dir", str(tmp_root / "data"),
            "--out-dir", str(out_dir),
            "--epochs", "2",
            "--batch-size", "4",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
        onnx_file = out_dir / "part_cls_custom.onnx"
        rep_file = out_dir / "custom_finetune_report.json"
        calib_dir = out_dir / "calib_custom_npy"
        assert onnx_file.is_file() and rep_file.is_file() and calib_dir.is_dir()

        rep = json.loads(rep_file.read_text(encoding="utf-8"))
        onnx_kb = round(onnx_file.stat().st_size / 1024.0, 2)
        calib_cnt = len(list(calib_dir.glob("*.npy")))

        verify_code = (
            "import onnxruntime as ort, numpy as np, json, sys; "
            "s = ort.InferenceSession(sys.argv[1], providers=['CPUExecutionProvider']); "
            "outs = s.run(None, {'input': np.zeros((1,3,224,224), dtype=np.float32)}); "
            "print(json.dumps([list(o.shape) for o in outs]))"
        )
        v_proc = subprocess.run(
            ["uv", "run", "--offline", "--python", "3.10", "--with", "onnxruntime", "--with", "protobuf<7.37", "--with", "numpy==1.26.4", "python", "-c", verify_code, str(onnx_file)],
            capture_output=True, text=True, check=True,
        )
        shapes = json.loads(v_proc.stdout.strip().splitlines()[-1])
        assert shapes == [[1, 2], [1, 2], [1, 1, 28, 28]], f"Unexpected ONNX shapes: {shapes}"

        record_case(
            results,
            "TC-AI-FT01",
            "Layer 3: 真机闭环增量微调",
            "加载 industrial_backbone.pt 增量微调、静态 ONNX 导出与校准集构建",
            t0,
            True,
            f"基座={rep['backbone']} | 2轮微调导出 ONNX ({onnx_kb} KB) 张量 {shapes} | 校准帧={calib_cnt}",
            {
                "backbone": rep["backbone"],
                "onnx_kb": onnx_kb,
                "calib_samples": calib_cnt,
                "shapes": shapes,
                "val_acc": rep["fp32_metrics"]["accuracy"],
                "log_tail": proc.stdout.strip().splitlines()[-5:],
            },
        )
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    print("=" * 74)
    print("DNK230D v6.0 本机自动化功能测试开始 (Layers 1 ~ 3)")
    print("=" * 74)
    t_all = time.perf_counter()

    run_layer1_firmware_tests(results)
    latencies = run_layer2_api_ws_tests(results)
    run_layer3_finetune_test(results)

    total_ms = round((time.perf_counter() - t_all) * 1000.0, 2)
    passed = sum(1 for r in results if r["passed"])
    summary = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "python_version": sys.version.split()[0],
        "total_cases": len(results),
        "passed_cases": passed,
        "failed_cases": len(results) - passed,
        "total_elapsed_ms": total_ms,
        "endpoint_latencies_ms": latencies,
        "cases": results,
    }
    out_json = REPORT_DIR / "local_test_results.json"
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 74)
    print(f"Layers 1~3 完成: {passed}/{len(results)} PASS | 总耗时 {total_ms} ms -> {out_json}")
    print("=" * 74)


if __name__ == "__main__":
    main()
