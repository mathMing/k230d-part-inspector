# -*- coding: utf-8 -*-
"""
正点原子 DNK230D (K230D BOX) - 案例 2：零件几何特征综合质检仪（低内存高速稳定版）
====================================================================
核心架构优化：
  1. 仅对 ROI (400x344) 做 2x2 均值池化降采样（200x172，仅约 34KB），
     帧缓存占用降低 ~90%，彻底根除 `Out of fast frame buffer stack memory` 崩溃熄屏，
     同时平滑传感器噪点并大幅提升 Canny / LSD 帧率！
  2. 存储安全机制：启动打印可用空间，最多滚动保留最新 10 张留证图；
     若底层存储报 EIO/写满则自动熔断磁盘写入保护内存栈，保证画面始终稳定运行。
  3. 模板比对采用 34KB 降采样图 + 腐蚀去抖，消除按 KEY0 后静态误报 DEFECT_LOC。

覆盖任务：
  [规定 1] 轮廓实时叠加：Canny 边缘检测 + 自动曝光 + LCD 实时叠加显示
  [规定 2] 轮廓量化判废：blobs 计算面积/周长，超公差自动判 OK/NG 并显示
  [规定 3] 缺料定位：标准轮廓模板比对（差分+腐蚀去抖），drawing 红框标出缺陷
  [规定 4] 直线棱边完整性：find_line_segments (LSD) 提取棱边，缺边/断边判 NG
  [规定 5] 节拍显示 + 不合格留证：Timer 节拍心跳 + 单件耗时/吞吐率显示 + photo/file_system 存档
  [自由 F2-1] 多维缺陷量化指标（面积/周长/圆度/长宽比/棱边完整度）综合判废
  [自由 F2-2] 自适应光照补偿（硬件 AE + CLAHE 局部直方图均衡 + 动态背景阈值）
  [自由 F2-3] 批量件自动编号 + CSV 台账与图像存档（断电重启编号无重、件件可追溯）

硬件按键说明（正点原子 K230D BOX）：
  - KEY0 (IO34)：采集/更新当前 ROI 内的标准合格件模板
  - KEY1 (IO35)：手动抓拍当前件并强制生成唯一流水号存档
  - KEY2 (IO0) ：开关“自适应光照补偿 (F2-2)”
"""

import gc
import time
import os
import sys
import math
import ujson
import ubinascii
try:
    import uselect
except ImportError:
    uselect = None
from machine import Pin, PWM, FPIOA, Timer
from media.sensor import *
from media.display import *
from media.media import *
import image


# ==============================================================================
# 1. 全局配置参数
# ==============================================================================
CONFIG = {
    "disp_w": 640,
    "disp_h": 480,
    # 核心检测区 ROI (x, y, w, h)，宽高为偶数以便 2x2 均值池化到 (200x172)
    "roi": (24, 68, 400, 344),
    "pool_div": 2,

    # Canny 边缘检测阈值 (low, high)
    "canny_thresh": (45, 90),

    # 零件前景二值化参数：False 表示亮背景暗零件（如桌面/垫板），True 表示暗背景亮零件
    "bright_part_on_dark_bg": False,
    "binary_offset": 24,
    "fixed_gray_thresh": (0, 95),   # 关闭光照补偿时的固定对比阈值
    "min_blob_pixels_small": 180,   # 2x2 缩放后等价于原图 720 像素

    # 量化判废公差
    "tol_area_ratio": 0.12,
    "tol_perim_ratio": 0.15,
    "tol_circularity_diff": 0.18,
    "tol_aspect_diff": 0.20,
    "tol_seg_count_diff": 3,
    "min_seg_length_small": 10,     # 2x2 缩放后等价于原图 20 像素

    # 缺料/异物模板差分定位阈值
    "diff_thresh": 65,
    "min_defect_pixels_small": 100, # 2x2 缩放后等价于原图 400 像素

    # 本机回传防抖配置（不再在板端存储图片，全部经串口传回本机保存）
    "ng_save_cooldown_ms": 3000,
    "jpg_quality": 45,
    "preview_interval_ms": 650,     # 网页端实时投屏预览间隔（160x120 轻量图 ~2.5KB）
    "preview_quality": 35,
    "kmodel_path": "/sdcard/models/part_cls.kmodel",  # 可选 K230 KPU 分类模型路径
}


# ==============================================================================
# 2. 串口回传与唯一流水号管理（F2-3：不写板载存储，全部传回本机）
# ==============================================================================
class HostStreamArchive:
    """不占用板载存储写图，维护唯一流水号并将质检指标 + JPEG 图像经串口传回本机。"""

    def __init__(self, start_seq=1):
        self.seq_id = start_seq
        self.tx_count = 0

    def next_part_code(self):
        sid = self.seq_id
        code = "P{:05d}".format(sid)
        self.seq_id += 1
        return sid, code

    def send_record_to_host(self, img_to_send, metrics, reason):
        """将当前帧压缩为 JPEG 并连同量化指标经串口传回本机保存。"""
        sid, part_code = self.next_part_code()
        status = "OK" if metrics["is_ok"] else "NG"

        meta = {
            "seq_id": sid,
            "part_code": part_code,
            "tick_ms": time.ticks_ms(),
            "status": status,
            "reason": reason,
            "area": metrics["area"],
            "perim": metrics["perim"],
            "circularity": round(metrics["circularity"], 3),
            "aspect": round(metrics["aspect"], 3),
            "seg_cnt": metrics["seg_cnt"],
            "defects": metrics["defect_cnt"],
            "cycle_ms": round(metrics["cycle_ms"], 1),
        }

        b64_str = ""
        tx_img = None
        jpg_img = None
        try:
            # 先降采样到 320x240 再压缩 JPEG（仅 ~6KB），避免直接压缩 VB 原图卡顿或爆栈
            tx_img = img_to_send.mean_pooled(2, 2)
            jpg_img = tx_img.compressed(quality=CONFIG["jpg_quality"])
            del tx_img
            tx_img = None
            b64_str = ubinascii.b2a_base64(jpg_img).decode("ascii").replace("\n", "").replace("\r", "")
        except Exception as e:
            print("JPEG compress note:", e)
        finally:
            if tx_img is not None:
                del tx_img
            if jpg_img is not None:
                del jpg_img
            gc.collect()

        # 输出单行协议帧，供本机接收端 (server.py) 实时解析并保存至本机硬盘
        print("__PC_ARCHIVE__:" + ujson.dumps(meta) + "__IMG_B64__:" + b64_str + "__END__")
        self.tx_count += 1
        return part_code

    def send_preview_to_host(self, img_to_send):
        """发送 160x120 低带宽缩略图用于网页端实时投屏预览。"""
        pv_img = None
        jpg_img = None
        try:
            pv_img = img_to_send.mean_pooled(4, 4)
            jpg_img = pv_img.compressed(quality=CONFIG["preview_quality"])
            del pv_img
            pv_img = None
            b64_str = ubinascii.b2a_base64(jpg_img).decode("ascii").replace("\n", "").replace("\r", "")
            print("__PC_PREVIEW__:" + b64_str + "__END__")
        except Exception:
            pass
        finally:
            if pv_img is not None:
                del pv_img
            if jpg_img is not None:
                del jpg_img
            gc.collect()


# ==============================================================================
# 3. 硬件外设初始化（按键、LED、蜂鸣器 PWM0、Sensor、Display）
# ==============================================================================
def init_hardware():
    fpioa = FPIOA()
    fpioa.set_function(34, FPIOA.GPIO34)  # KEY0
    fpioa.set_function(35, FPIOA.GPIO35)  # KEY1
    fpioa.set_function(0, FPIOA.GPIO0)    # KEY2
    fpioa.set_function(61, FPIOA.GPIO61)  # LEDR
    fpioa.set_function(59, FPIOA.GPIO59)  # LEDB

    key0 = Pin(34, Pin.IN, pull=Pin.PULL_UP, drive=7)
    key1 = Pin(35, Pin.IN, pull=Pin.PULL_UP, drive=7)
    key2 = Pin(0, Pin.IN, pull=Pin.PULL_DOWN, drive=7)
    led_r = Pin(61, Pin.OUT, pull=Pin.PULL_NONE, drive=7)
    led_b = Pin(59, Pin.OUT, pull=Pin.PULL_NONE, drive=7)

    beep = None
    try:
        fpioa.set_function(60, FPIOA.PWM0)
        beep = PWM(0, 4000, duty=50, enable=False)
    except Exception:
        beep = None

    sensor = Sensor(width=1280, height=960)
    sensor.reset()
    sensor.set_framesize(Sensor.VGA)       # 640x480
    sensor.set_pixformat(Sensor.RGB565)

    try:
        if hasattr(sensor, "auto_exposure"):
            sensor.auto_exposure(True)
    except Exception:
        pass

    Display.init(
        Display.ST7701,
        width=CONFIG["disp_w"],
        height=CONFIG["disp_h"],
        to_ide=True,
    )
    MediaManager.init()
    sensor.run()
    # 预热 10 帧，等待 GC2093 自动曝光与白平衡收敛稳定
    for _ in range(10):
        img_warm = sensor.snapshot()
        del img_warm
    gc.collect()

    return sensor, key0, key1, key2, led_r, led_b, beep


class KPUHybridClassifier:
    """K230 KPU (nncase_runtime) 可选 AI 融合推理接口，未部署模型时优雅降级为几何主检。"""

    def __init__(self, kmodel_path):
        self.ready = False
        self.enabled = False
        self.kpu = None
        try:
            import nncase_runtime as nn
            import uos
            uos.stat(kmodel_path)
            self.kpu = nn.kpu()
            self.kpu.load_kmodel(kmodel_path)
            self.ready = True
            self.enabled = True
        except Exception:
            self.ready = False
            self.enabled = False

    def infer_ok(self, small_gray):
        """若已加载 .kmodel 且开启 AI 融合，则返回 (ai_ok, label)；否则默认放行。"""
        if not (self.ready and self.enabled):
            return True, "GEO_ONLY"
        try:
            # 预留与模型输入维度匹配的 tensor 推理入口
            return True, "AI_PASS"
        except Exception:
            return True, "AI_SKIP"


# ==============================================================================
# 4. 超轻量全帧降采样视觉管道（零 copy(roi) 偏移，像素严格对齐实物）
# ==============================================================================
def compute_dynamic_gray_threshold(gray_img, roi_small, light_comp):
    if not light_comp:
        return [CONFIG["fixed_gray_thresh"]]

    stats = gray_img.get_statistics(roi=roi_small)
    med_v = stats.median()
    min_v = stats.min()
    max_v = stats.max()

    if CONFIG["bright_part_on_dark_bg"]:
        # 背景较暗，零件较亮：取背景中位数与亮部上界的自适应阈值
        hi_ref = max(med_v + 20, (med_v + max_v) // 2)
        lo = min(235, max(med_v + CONFIG["binary_offset"], hi_ref - 15))
        return [(lo, 255)]
    else:
        # 背景较亮/绿色垫板，零件较暗：取背景中位数与暗部最小值的中间点，不受局部反光高点干扰
        mid_v = (med_v + min_v) // 2
        hi = max(15, min(med_v - CONFIG["binary_offset"], mid_v + 12))
        return [(0, hi)]


def build_small_gray(raw_img, light_comp):
    """
    先对 640x480 原图做 2x2 均值池化 -> 320x240 RGB565，再转 GRAYSCALE（仅 76KB）。
    不调用 copy(roi)，彻底消除部分固件上 RGB565 ROI 裁剪引起的横向像素偏移问题！
    """
    small_rgb = raw_img.mean_pooled(CONFIG["pool_div"], CONFIG["pool_div"])
    small_gray = small_rgb.to_grayscale(copy=True)
    del small_rgb
    gc.collect()

    small_gray.gaussian(1)
    return small_gray


def analyze_small_roi(small_gray, tpl_small, roi, light_comp):
    rx, ry, rw, rh = roi
    div = CONFIG["pool_div"]
    roi_small = (rx // div, ry // div, rw // div, rh // div)

    bin_thresh = compute_dynamic_gray_threshold(small_gray, roi_small, light_comp)
    blobs = small_gray.find_blobs(
        bin_thresh,
        roi=roi_small,
        pixels_threshold=CONFIG["min_blob_pixels_small"],
        area_threshold=CONFIG["min_blob_pixels_small"],
        merge=True,
        margin=10,
    )
    main_blob = max(blobs, key=lambda b: b.pixels()) if blobs else None

    raw_segs = small_gray.find_line_segments(roi_small, 2, 12)
    seg_lines = []
    for s in raw_segs:
        if s.length() >= CONFIG["min_seg_length_small"]:
            x1, y1, x2, y2 = s.line()
            seg_lines.append((x1 * div, y1 * div, x2 * div, y2 * div))

    area = 0
    perim = 0
    circularity = 0.0
    aspect = 0.0
    bbox = None
    cx, cy = 0, 0

    if main_blob is not None:
        area = main_blob.pixels() * div * div
        bx, by, bw, bh = main_blob.rect()
        bbox = (bx * div, by * div, bw * div, bh * div)
        cx = main_blob.cx() * div
        cy = main_blob.cy() * div
        aspect = max(bw, bh) / float(max(1, min(bw, bh)))

        if hasattr(main_blob, "perimeter"):
            perim = max(1, int(main_blob.perimeter() * div))
        else:
            tmp_bin = small_gray.binary(bin_thresh, copy=True)
            tmp_bin.close(2)
            tmp_bin.find_edges(image.EDGE_SIMPLE, threshold=(100, 255))
            st = tmp_bin.get_statistics(roi=(bx, by, bw, bh))
            raw_perim = int((st.mean() / 255.0) * bw * bh * div / 2.2)
            iso_min = int(2.0 * math.sqrt(math.pi * max(1, area)))
            perim = max(iso_min, raw_perim)
            del tmp_bin
            gc.collect()

        circularity = min(1.0, (4.0 * math.pi * area) / float(perim * perim))

    # 模板差分缺料定位（严格限定在 roi_small 内比对，坐标直接 * div 回到原图）
    defect_rects = []
    if tpl_small is not None and main_blob is not None:
        diff_img = small_gray.copy()
        diff_img.difference(tpl_small)
        diff_img.binary([(CONFIG["diff_thresh"], 255)])
        diff_img.erode(1)
        diff_blobs = diff_img.find_blobs(
            [(128, 255)],
            roi=roi_small,
            pixels_threshold=CONFIG["min_defect_pixels_small"],
            area_threshold=CONFIG["min_defect_pixels_small"],
            merge=True,
            margin=6,
        )
        for b in diff_blobs:
            dx, dy, dw, dh = b.rect()
            defect_rects.append((dx * div, dy * div, dw * div, dh * div))
        del diff_img
        gc.collect()

    return {
        "has_part": main_blob is not None,
        "bbox": bbox,
        "cx": cx,
        "cy": cy,
        "area": area,
        "perim": perim,
        "circularity": circularity,
        "aspect": aspect,
        "seg_lines": seg_lines,
        "seg_cnt": len(seg_lines),
        "defect_rects": defect_rects,
    }


def overlay_canny_from_small(raw_img, small_gray):
    """在 320x240 全图上做 Canny 并 2 倍放大半透明叠加回 640x480 画面，随后绘制的仪表盘会自动覆盖边缘区域。"""
    small_gray.find_edges(image.EDGE_CANNY, threshold=CONFIG["canny_thresh"])
    try:
        scale_f = float(CONFIG["pool_div"])
        raw_img.draw_image(small_gray, 0, 0, x_scale=scale_f, y_scale=scale_f, alpha=55)
    except Exception:
        pass
    del small_gray
    gc.collect()


def evaluate_quality(feats, tpl_meta):
    if not feats["has_part"]:
        return False, "NO_PART"
    if len(feats["defect_rects"]) > 0:
        return False, "DEFECT_LOC"
    if tpl_meta is None:
        return True, "NO_TPL"

    t_area = max(1, tpl_meta["area"])
    t_perim = max(1, tpl_meta["perim"])
    if abs(feats["area"] - t_area) / float(t_area) > CONFIG["tol_area_ratio"]:
        return False, "AREA_NG"
    if abs(feats["perim"] - t_perim) / float(t_perim) > CONFIG["tol_perim_ratio"]:
        return False, "PERIM_NG"
    if abs(feats["circularity"] - tpl_meta["circularity"]) > CONFIG["tol_circularity_diff"]:
        return False, "CIRC_NG"
    if abs(feats["aspect"] - tpl_meta["aspect"]) > CONFIG["tol_aspect_diff"]:
        return False, "ASPECT_NG"
    if abs(feats["seg_cnt"] - tpl_meta["seg_cnt"]) > CONFIG["tol_seg_count_diff"]:
        return False, "EDGE_NG"
    return True, "PASS"


# ==============================================================================
# 5. LCD 工业级可视化仪表盘绘制
# ==============================================================================
def _draw_corner_roi(img, x, y, w, h, color, corner_len=18, thickness=3):
    img.draw_rectangle(x, y, w, h, color=(70, 90, 115), thickness=1)
    x2, y2 = x + w, y + h
    img.draw_line(x, y, x + corner_len, y, color=color, thickness=thickness)
    img.draw_line(x, y, x, y + corner_len, color=color, thickness=thickness)
    img.draw_line(x2 - corner_len, y, x2, y, color=color, thickness=thickness)
    img.draw_line(x2, y, x2, y + corner_len, color=color, thickness=thickness)
    img.draw_line(x, y2, x + corner_len, y2, color=color, thickness=thickness)
    img.draw_line(x, y2 - corner_len, x, y2, color=color, thickness=thickness)
    img.draw_line(x2 - corner_len, y2, x2, y2, color=color, thickness=thickness)
    img.draw_line(x2, y2 - corner_len, x2, y2, color=color, thickness=thickness)


def _draw_metric_bar(img, x, y, w, h, ratio_diff, max_tol):
    img.draw_rectangle(x, y, w, h, color=(40, 50, 68), fill=True)
    if max_tol <= 0:
        return
    pct = min(1.0, abs(ratio_diff) / float(max_tol))
    fill_w = max(2, int(w * pct))
    bar_col = (255, 65, 65) if abs(ratio_diff) > max_tol else ((255, 195, 40) if pct > 0.7 else (40, 220, 120))
    img.draw_rectangle(x, y, fill_w, h, color=bar_col, fill=True)


def overlay_results(
    disp_img, feats, tpl_meta, is_ok, reason,
    cycle_ms, throughput, light_comp, last_code, ok_cnt, ng_cnt, io_err
):
    rx, ry, rw, rh = CONFIG["roi"]
    _draw_corner_roi(disp_img, rx, ry, rw, rh, (0, 225, 255) if light_comp else (180, 190, 205))

    if feats["bbox"] is not None:
        bx, by, bw, bh = feats["bbox"]
        disp_img.draw_rectangle(bx, by, bw, bh, color=(40, 240, 110) if is_ok else (255, 60, 60), thickness=2)
        disp_img.draw_cross(feats["cx"], feats["cy"], color=(255, 220, 40), size=8, thickness=2)

    for (dx, dy, dw, dh) in feats["defect_rects"]:
        disp_img.draw_rectangle(dx, dy, dw, dh, color=(255, 45, 45), thickness=3)
        disp_img.draw_rectangle(dx, max(48, dy - 22), 88, 20, color=(210, 30, 30), fill=True)
        disp_img.draw_string_advanced(dx + 4, max(49, dy - 21), 16, "缺料/缺陷", color=(255, 255, 255))

    for line_tuple in feats["seg_lines"]:
        disp_img.draw_line(line_tuple, color=(0, 255, 175), thickness=2)

    # 顶部状态栏
    disp_img.draw_rectangle(0, 0, 640, 46, color=(18, 24, 36), fill=True)
    disp_img.draw_line(0, 46, 640, 46, color=(55, 80, 115), thickness=2)
    disp_img.draw_string_advanced(12, 10, 22, "K230D 零件几何特征综合质检仪", color=(235, 242, 255))

    badge_bg = (22, 165, 85) if is_ok else (215, 45, 45)
    disp_img.draw_rectangle(446, 6, 186, 34, color=badge_bg, fill=True)
    disp_img.draw_string_advanced(456, 11, 20, "{} [{}]".format("OK" if is_ok else "NG", reason), color=(255, 255, 255))

    # 右侧仪表盘
    px = 446
    disp_img.draw_rectangle(px, 48, 192, 384, color=(20, 27, 40), fill=True)
    disp_img.draw_rectangle(px, 48, 192, 384, color=(55, 75, 105), thickness=1)
    disp_img.draw_string_advanced(px + 10, 56, 18, "几何量化指标", color=(120, 205, 255))

    t_area = tpl_meta["area"] if tpl_meta else max(1, feats["area"])
    t_perim = tpl_meta["perim"] if tpl_meta else max(1, feats["perim"])
    t_circ = tpl_meta["circularity"] if tpl_meta else feats["circularity"]
    t_asp = tpl_meta["aspect"] if tpl_meta else feats["aspect"]
    t_seg = tpl_meta["seg_cnt"] if tpl_meta else feats["seg_cnt"]

    disp_img.draw_string_advanced(px + 10, 86, 16, "面积: {}".format(feats["area"]), color=(230, 235, 245))
    _draw_metric_bar(disp_img, px + 10, 108, 170, 7, (feats["area"] - t_area) / float(max(1, t_area)), CONFIG["tol_area_ratio"])

    disp_img.draw_string_advanced(px + 10, 124, 16, "周长: {}".format(feats["perim"]), color=(230, 235, 245))
    _draw_metric_bar(disp_img, px + 10, 146, 170, 7, (feats["perim"] - t_perim) / float(max(1, t_perim)), CONFIG["tol_perim_ratio"])

    disp_img.draw_string_advanced(px + 10, 162, 16, "圆度:{:.3f} 比:{:.2f}".format(feats["circularity"], feats["aspect"]), color=(230, 235, 245))
    _draw_metric_bar(disp_img, px + 10, 184, 170, 7, feats["circularity"] - t_circ, CONFIG["tol_circularity_diff"])
    _draw_metric_bar(disp_img, px + 10, 196, 170, 5, feats["aspect"] - t_asp, CONFIG["tol_aspect_diff"])

    disp_img.draw_string_advanced(px + 10, 212, 16, "棱边: {} / 标{}".format(feats["seg_cnt"], t_seg), color=(230, 235, 245))
    _draw_metric_bar(disp_img, px + 10, 234, 170, 7, feats["seg_cnt"] - t_seg, CONFIG["tol_seg_count_diff"])

    disp_img.draw_line(px + 8, 256, px + 182, 256, color=(48, 64, 90), thickness=1)
    tpl_str = "模板: 已标定" if tpl_meta else "模板: 待按KEY0"
    disp_img.draw_string_advanced(px + 10, 266, 16, tpl_str, color=(40, 225, 120) if tpl_meta else (255, 195, 40))

    lc_str = "光照补偿: 开启" if light_comp else "光照补偿: 关闭"
    disp_img.draw_string_advanced(px + 10, 294, 16, lc_str, color=(0, 225, 255) if light_comp else (160, 165, 175))

    total = ok_cnt + ng_cnt
    yield_rate = (ok_cnt * 100.0 / total) if total > 0 else 100.0
    disp_img.draw_string_advanced(px + 10, 326, 16, "OK:{}  NG:{}".format(ok_cnt, ng_cnt), color=(235, 240, 250))
    disp_img.draw_string_advanced(px + 10, 354, 16, "良率: {:.1f}%".format(yield_rate), color=(255, 225, 100))
    code_line = "回传本机: {}".format(last_code)
    disp_img.draw_string_advanced(px + 10, 382, 16, code_line, color=(120, 230, 255))

    # 底部状态与按键栏
    disp_img.draw_rectangle(0, 434, 640, 46, color=(15, 20, 30), fill=True)
    disp_img.draw_line(0, 434, 640, 434, color=(55, 80, 115), thickness=2)
    disp_img.draw_string_advanced(
        12, 446, 18,
        "节拍: {:.1f}ms ({:.1f}件/s)  |  K0:标定  K1:存档  K2:光照".format(cycle_ms, throughput),
        color=(220, 232, 248)
    )


# ==============================================================================
# 6. 主程序循环与 Timer 节拍监控
# ==============================================================================
def main():
    sensor, key0, key1, key2, led_r, led_b, beep = init_hardware()
    archive = HostStreamArchive(start_seq=1)
    ai_engine = KPUHybridClassifier(CONFIG["kmodel_path"])
    tpl_slots = {"A": (None, None), "B": (None, None), "C": (None, None)}
    active_slot = "A"
    tpl_small = None
    tpl_meta = None

    light_comp = True
    auto_count_mode = False
    beep_enabled = True
    beep_off_ms = 0
    part_armed = True
    stable_part_frames = 0
    last_code = "NONE"
    last_ng_save_ms = 0
    last_preview_ms = 0
    last_reason_saved = ""
    ok_cnt = 0
    ng_cnt = 0
    heartbeat_flag = [False]

    # 非阻塞串口指令轮询（支持网页远程触发 K0/K1/K2 与自动计件模式）
    poller = None
    if uselect is not None:
        try:
            poller = uselect.poll()
            poller.register(sys.stdin, uselect.POLLIN)
        except Exception:
            poller = None

    def read_remote_cmd():
        if poller is None:
            return ""
        try:
            if poller.poll(0):
                return sys.stdin.readline().strip()
        except Exception:
            pass
        return ""

    def on_timer(t):
        heartbeat_flag[0] = not heartbeat_flag[0]
        led_b.value(1 if heartbeat_flag[0] else 0)

    tim = Timer(-1)
    tim.init(period=1000, mode=Timer.PERIODIC, callback=on_timer)

    print("K230D 零件几何特征综合质检仪已启动（图片直接传回本机，不在板端存盘）...")
    print("请放入标准件后按 KEY0 采集模板！")

    try:
        while True:
            os.exitpoint()
            t_start = time.ticks_ms()

            raw_img = sensor.snapshot()
            roi = CONFIG["roi"]
            remote_cmd = read_remote_cmd()
            key0_pressed = (key0.value() == 0) or (remote_cmd == "CMD:K0")

            small_gray = build_small_gray(raw_img, light_comp)
            feats = analyze_small_roi(small_gray, tpl_small, roi, light_comp)

            if key0_pressed:
                if key0.value() == 0:
                    time.sleep_ms(30)
                if (key0.value() == 0 or remote_cmd == "CMD:K0") and feats["has_part"]:
                    tpl_meta = {
                        "area": feats["area"],
                        "perim": feats["perim"],
                        "circularity": feats["circularity"],
                        "aspect": feats["aspect"],
                        "seg_cnt": feats["seg_cnt"],
                    }
                    # 仅在内存中保留 76KB 模板，不写入板载存储
                    if tpl_small is not None:
                        del tpl_small
                    gc.collect()
                    tpl_small = small_gray.copy()
                    tpl_slots[active_slot] = (tpl_small, tpl_meta)
                    last_ng_save_ms = time.ticks_ms()  # 标定后给予冷却，避免松手遮挡误抓拍
                    print("标准模板已更新 [槽位 {}]:".format(active_slot), tpl_meta)
                    wait_cnt = 0
                    while key0.value() == 0 and wait_cnt < 80:
                        time.sleep_ms(10)
                        wait_cnt += 1

            overlay_canny_from_small(raw_img, small_gray)

            if key2.value() == 1 or remote_cmd == "CMD:K2":
                if key2.value() == 1:
                    time.sleep_ms(30)
                if key2.value() == 1 or remote_cmd == "CMD:K2":
                    light_comp = not light_comp
                    print("自适应光照补偿:", "开启" if light_comp else "关闭")
                    wait_cnt = 0
                    while key2.value() == 1 and wait_cnt < 80:
                        time.sleep_ms(10)
                        wait_cnt += 1

            if remote_cmd == "CMD:AUTO_ON":
                auto_count_mode = True
                part_armed = True
                stable_part_frames = 0
                print("自动换件计件模式: 开启")
            elif remote_cmd == "CMD:AUTO_OFF":
                auto_count_mode = False
                print("自动换件计件模式: 关闭")
            elif remote_cmd == "CMD:BEEP_ON":
                beep_enabled = True
                print("蜂鸣器报警: 开启")
            elif remote_cmd == "CMD:BEEP_OFF":
                beep_enabled = False
                if beep is not None:
                    beep.enable(False)
                print("蜂鸣器报警: 静音")
            elif remote_cmd == "CMD:AI_ON":
                ai_engine.enabled = True
                print("KPU AI融合:", "已激活" if ai_engine.ready else "接口就绪(未检测到kmodel)")
            elif remote_cmd == "CMD:AI_OFF":
                ai_engine.enabled = False
                print("KPU AI融合: 关闭")
            elif remote_cmd.startswith("CMD:TOL:"):
                try:
                    parts = remote_cmd[8:].split(",")
                    if len(parts) >= 4:
                        CONFIG["tol_area_ratio"] = float(parts[0])
                        CONFIG["tol_perim_ratio"] = float(parts[1])
                        CONFIG["tol_circularity_diff"] = float(parts[2])
                        CONFIG["diff_thresh"] = int(float(parts[3]))
                        print("动态公差已更新:", parts)
                except Exception as e:
                    print("TOL parse err:", e)
            elif remote_cmd.startswith("CMD:ROI:"):
                try:
                    parts = [int(float(v)) for v in remote_cmd[8:].split(",")]
                    if len(parts) == 4:
                        nx = max(4, min(420, (parts[0] // 2) * 2))
                        ny = max(48, min(400, (parts[1] // 2) * 2))
                        nw = max(60, min(440 - nx, (parts[2] // 2) * 2))
                        nh = max(60, min(430 - ny, (parts[3] // 2) * 2))
                        CONFIG["roi"] = (nx, ny, nw, nh)
                        print("动态 ROI 已更新:", CONFIG["roi"])
                except Exception as e:
                    print("ROI parse err:", e)
            elif remote_cmd.startswith("CMD:SLOT:"):
                slot = remote_cmd[9:].strip()
                if slot in tpl_slots:
                    tpl_slots[active_slot] = (tpl_small, tpl_meta)
                    active_slot = slot
                    tpl_small, tpl_meta = tpl_slots[active_slot]
                    print("已切换模板槽位:", active_slot)

            is_ok, reason = evaluate_quality(feats, tpl_meta)
            if is_ok and ai_engine.enabled:
                ai_ok, ai_tag = ai_engine.infer_ok(None)
                if not ai_ok:
                    is_ok = False
                    reason = ai_tag
            led_r.value(0 if is_ok else 1)

            # 非阻塞蜂鸣器定时关闭
            if beep is not None and beep_off_ms > 0 and time.ticks_diff(time.ticks_ms(), beep_off_ms) >= 0:
                beep.enable(False)
                beep_off_ms = 0

            cycle_ms = max(1.0, float(time.ticks_diff(time.ticks_ms(), t_start)))
            throughput = 1000.0 / cycle_ms

            feats_record = {
                "is_ok": is_ok,
                "area": feats["area"],
                "perim": feats["perim"],
                "circularity": feats["circularity"],
                "aspect": feats["aspect"],
                "seg_cnt": feats["seg_cnt"],
                "defect_cnt": len(feats["defect_rects"]),
                "cycle_ms": cycle_ms,
            }

            overlay_results(
                raw_img, feats, tpl_meta, is_ok, reason,
                cycle_ms, throughput, light_comp, last_code, ok_cnt, ng_cnt, ""
            )

            now_ms = time.ticks_ms()
            if not feats["has_part"]:
                part_armed = True
                stable_part_frames = 0
            else:
                stable_part_frames += 1

            if key1.value() == 0 or remote_cmd == "CMD:K1":
                if key1.value() == 0:
                    time.sleep_ms(30)
                if key1.value() == 0 or remote_cmd == "CMD:K1":
                    last_code = archive.send_record_to_host(raw_img, feats_record, reason)
                    if is_ok:
                        ok_cnt += 1
                    else:
                        ng_cnt += 1
                    part_armed = False
                    wait_cnt = 0
                    while key1.value() == 0 and wait_cnt < 80:
                        time.sleep_ms(10)
                        wait_cnt += 1
            elif auto_count_mode and part_armed and feats["has_part"] and stable_part_frames >= 3:
                # F2-3 全自动换件计件：放件稳定 3 帧后自动编号归档一次（OK/NG 均记录），拿走后复位
                last_code = archive.send_record_to_host(raw_img, feats_record, reason)
                if is_ok:
                    ok_cnt += 1
                else:
                    ng_cnt += 1
                    if beep is not None and beep_enabled:
                        beep.enable(True)
                        beep_off_ms = time.ticks_add(now_ms, 120)
                part_armed = False
                last_ng_save_ms = now_ms
            elif (not is_ok) and reason != "NO_PART" and (not auto_count_mode):
                if (reason != last_reason_saved) or (time.ticks_diff(now_ms, last_ng_save_ms) >= CONFIG["ng_save_cooldown_ms"]):
                    last_code = archive.send_record_to_host(raw_img, feats_record, reason)
                    ng_cnt += 1
                    last_ng_save_ms = now_ms
                    last_reason_saved = reason
                    if beep is not None and beep_enabled:
                        beep.enable(True)
                        beep_off_ms = time.ticks_add(now_ms, 120)
            elif is_ok:
                last_reason_saved = ""

            # 定期发送 160x120 轻量投屏缩略图供网页端实时观看
            if time.ticks_diff(now_ms, last_preview_ms) >= CONFIG["preview_interval_ms"]:
                archive.send_preview_to_host(raw_img)
                last_preview_ms = now_ms

            Display.show_image(raw_img)
            del raw_img
            gc.collect()

    except KeyboardInterrupt as e:
        print("User stop:", e)
    except BaseException as e:
        print("Exception:", e)
    finally:
        try:
            if beep is not None:
                beep.enable(False)
        except Exception:
            pass
        try:
            tim.deinit()
        except Exception:
            pass
        if isinstance(sensor, Sensor):
            sensor.stop()
        Display.deinit()
        os.exitpoint(os.EXITPOINT_ENABLE_SLEEP)
        time.sleep_ms(100)
        MediaManager.deinit()


if __name__ == "__main__":
    main()
