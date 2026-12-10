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
import sys as _py_sys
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
import sys
import image


# ==============================================================================
# 1. 全局配置参数
# ==============================================================================
CONFIG = {
    "disp_w": 640,
    "disp_h": 480,
    "use_camera": True,             # True=尝试探测CSI摄像头；False=直接禁用摄像头并用板端仿真流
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
    "tol_straightness_px": 8.0,     # 直线棱边最大正交弓高/偏离阈值 (全分辨率 px)
    "min_seg_length_small": 10,     # 2x2 缩放后等价于原图 20 像素

    # 缺料/异物模板差分定位阈值
    "diff_thresh": 65,
    "min_defect_pixels_small": 100, # 2x2 缩放后等价于原图 400 像素

    # 位姿无关模板配准参数（质心平移 + 主轴角度对齐）
    "align_enabled": True,
    "align_min_aspect": 1.08,
    "align_min_angle_deg": 2.0,

    # 双模安全留证配置（联机走 921600 串口零写盘；脱机走 /data 或 /sdcard 20 张环形淘汰 + EIO 熔断）
    "sd_max_images": 20,
    "ng_save_cooldown_ms": 3000,
    "jpg_quality": 45,
    "preview_interval_ms": 650,     # 网页端实时投屏预览间隔（160x120 轻量图 ~2.5KB）
    "preview_quality": 35,
    "kmodel_path": "/sdcard/models/part_cls.kmodel",            # 可选 K230 KPU 三合一/分类模型路径
    "uni16_kmodel_path": "/sdcard/models/part_uni16.kmodel",    # 16 域工业统一预训练通用模型
    "custom_kmodel_path": "/sdcard/models/part_cls_custom.kmodel",  # 真机闭环微调专精模型
    "patchcore_kmodel_path": "/sdcard/models/patchcore_feat.kmodel",  # PatchCore-Lite 无监督特征模型
    "ai_ng_thresh": 0.55,
    "ai_map_thresh": 0.45,
    "pcore_thresh": 0.28,
    "pcore_max_protos": 240,
    "ai_infer_interval": 2,         # 开启 KPU 时每 2 帧推理一次以保持 >= 6 FPS
    "preview_fast_interval_ms": 180,

    # 工业 PLC 气动剔除 / 心跳 GPIO (富余 IO42/IO43/IO44)
    "plc_ng_pin": 42,
    "plc_ok_pin": 43,
    "plc_hb_pin": 44,
    "plc_pulse_ms": 80,
}


# ==============================================================================
# 2. 双模自适应安全留证引擎（联机纯串口零写盘 + 脱机环形淘汰 + EIO 熔断）
# ==============================================================================
class HybridSafeArchive:
    """
    双模故障安全留证管理器：
      - 联机模式（收到上位机 CMD 或 start_seq > 1）：零写盘，通过 921600bps 串口传回 PC；
      - 脱机独立运行模式：探测 /data/qc_archive -> /sdcard/qc_archive，seq_counter.txt 断电续号，
        os.statvfs 容量守卫 + 最多保留 sd_max_images(20) 张滚动淘汰 + OSError/EIO 瞬时熔断防爆栈。
    """

    CSV_HEADER = (
        "seq_id,part_code,tick_ms,status,reason,area,perim,circularity,aspect,"
        "seg_cnt,straightness,defects,cycle_ms,pose_dx,pose_dy,pose_deg,"
        "ai_label,ai_conf,ai_subtype,anomaly_score,ai_mode\n"
    )

    def __init__(self, start_seq=1, host_connected=None, archive_roots=None):
        self.seq_id = int(start_seq)
        self.tx_count = 0
        self.host_connected = bool(self.seq_id > 1) if host_connected is None else bool(host_connected)
        self.force_sd_save = False
        self.disk_circuit_broken = False
        self.archive_dir = None
        self.saved_imgs = []
        self.archive_roots = list(archive_roots) if archive_roots else ["/data/qc_archive", "/sdcard/qc_archive"]
        if not self.host_connected:
            self._probe_local_storage()

    def _probe_local_storage(self):
        for root in self.archive_roots:
            try:
                norm_root = root.replace("\\", "/")
                parent = norm_root.rsplit("/", 1)[0] or "/"
                try:
                    os.listdir(parent)
                except Exception:
                    continue
                for sub in (root, root + "/images"):
                    try:
                        os.mkdir(sub)
                    except OSError:
                        pass
                seq_file = root + "/seq_counter.txt"
                try:
                    with open(seq_file, "r") as sf:
                        last_val = int(sf.read().strip() or "0")
                        if not self.host_connected and last_val >= self.seq_id:
                            self.seq_id = last_val + 1
                except Exception:
                    pass
                try:
                    existing = [fn for fn in os.listdir(root + "/images") if fn.lower().endswith(".jpg")]
                    existing.sort()
                    self.saved_imgs = existing
                except Exception:
                    self.saved_imgs = []
                csv_path = root + "/qc_log.csv"
                need_hdr = False
                try:
                    st = os.stat(csv_path)
                    if st[6] == 0:
                        need_hdr = True
                except OSError:
                    need_hdr = True
                if need_hdr:
                    with open(csv_path, "w") as cf:
                        cf.write(self.CSV_HEADER)
                self.archive_dir = root
                return
            except Exception:
                continue

    def _has_free_space(self, min_bytes=2 * 1024 * 1024):
        if not self.archive_dir or not hasattr(os, "statvfs"):
            return True
        try:
            st = os.statvfs(self.archive_dir)
            free_bytes = int(st[0]) * int(st[3])
            return free_bytes >= min_bytes
        except Exception:
            return True

    def notify_host_cmd(self):
        self.host_connected = True

    def mode_tag(self):
        if self.disk_circuit_broken and (self.force_sd_save or not self.host_connected):
            return "SD_ERR"
        if self.force_sd_save or (not self.host_connected and self.archive_dir):
            return "SD_RING"
        return "PC_STREAM"

    def next_part_code(self):
        sid = self.seq_id
        code = "P{:05d}".format(sid)
        self.seq_id += 1
        return sid, code

    def _evict_oldest_if_needed(self, max_imgs):
        while len(self.saved_imgs) > max_imgs:
            old_name = self.saved_imgs.pop(0)
            try:
                os.remove(self.archive_dir + "/images/" + old_name)
            except Exception:
                pass

    def _write_local_ring(self, sid, part_code, tick_ms, status, reason, metrics, jpg_bytes):
        if self.disk_circuit_broken or not self.archive_dir:
            return False
        try:
            max_imgs = max(1, int(CONFIG.get("sd_max_images", 20)))
            if jpg_bytes is not None:
                if not self._has_free_space():
                    self._evict_oldest_if_needed(max(0, len(self.saved_imgs) - 2))
                if self._has_free_space():
                    img_name = "{}_{}.jpg".format(part_code, status)
                    with open(self.archive_dir + "/images/" + img_name, "wb") as jf:
                        jf.write(jpg_bytes)
                    self.saved_imgs.append(img_name)
                    self._evict_oldest_if_needed(max_imgs)

            csv_line = (
                "{},{},{},{},{},{},{},{:.3f},{:.3f},{},{:.2f},{},{:.1f},{},{},{:.1f},{},{:.3f},{},{:.3f},{}\n"
            ).format(
                sid, part_code, tick_ms, status, reason,
                int(metrics.get("area", 0)), int(metrics.get("perim", 0)),
                float(metrics.get("circularity", 0.0)), float(metrics.get("aspect", 0.0)),
                int(metrics.get("seg_cnt", 0)), float(metrics.get("straightness", 0.0)),
                int(metrics.get("defect_cnt", 0)), float(metrics.get("cycle_ms", 0.0)),
                int(metrics.get("pose_dx", 0)), int(metrics.get("pose_dy", 0)),
                float(metrics.get("pose_deg", 0.0)), str(metrics.get("ai_label", "GEO_ONLY")),
                float(metrics.get("ai_conf", 0.0)), str(metrics.get("ai_subtype", "NONE")),
                float(metrics.get("anomaly_score", 0.0)), str(metrics.get("ai_mode", "TRITASK")),
            )
            with open(self.archive_dir + "/qc_log.csv", "a") as cf:
                cf.write(csv_line)
            with open(self.archive_dir + "/seq_counter.txt", "w") as sf:
                sf.write(str(sid))
            return True
        except Exception:
            self.disk_circuit_broken = True
            return False

    def send_record_to_host(self, img_to_send, metrics, reason):
        """将当前帧压缩为 JPEG 并连同量化指标经串口传回本机保存，脱机时执行安全环形落盘。"""
        sid, part_code = self.next_part_code()
        status = "OK" if metrics.get("is_ok", False) else "NG"
        tick_ms = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)

        meta = {
            "seq_id": sid,
            "part_code": part_code,
            "tick_ms": tick_ms,
            "status": status,
            "reason": reason,
            "area": metrics["area"],
            "perim": metrics["perim"],
            "circularity": round(metrics["circularity"], 3),
            "aspect": round(metrics["aspect"], 3),
            "seg_cnt": metrics["seg_cnt"],
            "straightness": round(float(metrics.get("straightness", 0.0)), 2),
            "defects": metrics["defect_cnt"],
            "cycle_ms": round(metrics["cycle_ms"], 1),
            "pose_dx": int(metrics.get("pose_dx", 0)),
            "pose_dy": int(metrics.get("pose_dy", 0)),
            "pose_deg": round(float(metrics.get("pose_deg", 0.0)), 1),
            "ai_label": str(metrics.get("ai_label", "GEO_ONLY")),
            "ai_conf": round(float(metrics.get("ai_conf", 0.0)), 3),
            "ai_ms": round(float(metrics.get("ai_ms", 0.0)), 1),
            "ai_subtype": str(metrics.get("ai_subtype", "NONE")),
            "anomaly_score": round(float(metrics.get("anomaly_score", 0.0)), 3),
            "ai_mode": str(metrics.get("ai_mode", "TRITASK")),
            "ai_heat_boxes": metrics.get("ai_heat_boxes", []),
            "ai_heatmap_shape": metrics.get("ai_heatmap_shape", []),
            "ai_heatmap_b64": str(metrics.get("ai_heatmap_b64", "")),
            "storage_mode": self.mode_tag(),
        }

        b64_str = ""
        jpg_bytes = None
        tx_img = None
        jpg_img = None
        if img_to_send is not None:
            try:
                # 先降采样到 320x240 再压缩 JPEG（仅 ~6KB），避免直接压缩 VB 原图卡顿或爆栈
                tx_img = img_to_send.mean_pooled(2, 2)
                jpg_img = tx_img.compressed(quality=CONFIG["jpg_quality"])
                del tx_img
                tx_img = None
                try:
                    jpg_bytes = jpg_img.to_bytes() if hasattr(jpg_img, "to_bytes") else bytes(jpg_img)
                except Exception:
                    jpg_bytes = jpg_img
                b64_str = ubinascii.b2a_base64(jpg_img).decode("ascii").replace("\n", "").replace("\r", "")
            except Exception as e:
                print("JPEG compress note:", e)
            finally:
                if tx_img is not None:
                    del tx_img
                if jpg_img is not None:
                    del jpg_img
                gc.collect()

        should_write_sd = (self.force_sd_save or (not self.host_connected)) and (not self.disk_circuit_broken)
        if should_write_sd and not self.archive_dir:
            self._probe_local_storage()
        if should_write_sd and self.archive_dir:
            self._write_local_ring(sid, part_code, tick_ms, status, reason, metrics, jpg_bytes)
            meta["storage_mode"] = self.mode_tag()

        # 输出单行协议帧，供本机接收端 (server.py) 实时解析并保存至本机硬盘
        print("__PC_ARCHIVE__:" + ujson.dumps(meta) + "__IMG_B64__:" + b64_str + "__END__")
        self.tx_count += 1
        return part_code

    def save_record(self, img_to_send, metrics, reason):
        return self.send_record_to_host(img_to_send, metrics, reason)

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


HostStreamArchive = HybridSafeArchive


# ==============================================================================
# 3. 硬件外设初始化（按键、LED、蜂鸣器 PWM0、Sensor、Display）
# ==============================================================================
def init_hardware(to_ide=True):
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

    sensor = None
    if CONFIG.get("use_camera", True):
        print("[STAGE] 1/4 FPIOA/GPIO OK, probing CSI0/1/2...")
        for sid in (2, 0, 1):
            for kw in ({"id": sid, "width": 1280, "height": 960}, {"id": sid}):
                try:
                    cand = Sensor(**kw)
                    cand.reset()
                    cand.set_framesize(Sensor.VGA)       # 640x480
                    cand.set_pixformat(Sensor.RGB565)
                    try:
                        if hasattr(cand, "set_auto_exposure"):
                            cand.set_auto_exposure(True)
                        elif hasattr(cand, "auto_exposure"):
                            cand.auto_exposure(True)
                    except Exception:
                        pass
                    sensor = cand
                    print("[STAGE] CSI Sensor 已就绪: id=", sid)
                    break
                except Exception as se:
                    sensor = None
                    print("[PROBE] sid", sid, kw, "->", se)
            if sensor is not None:
                break
    else:
        print("[STAGE] 1/4 已禁用 CSI 摄像头 (use_camera=False)，切换板端仿真图像流")

    print("[STAGE] 2/4 Display.init(ST7701, to_ide=", to_ide, ")...")
    try:
        Display.init(
            Display.ST7701,
            width=CONFIG["disp_w"],
            height=CONFIG["disp_h"],
            to_ide=to_ide,
        )
    except Exception:
        try:
            MediaManager.deinit()
        except Exception:
            pass
        Display.init(
            Display.ST7701,
            width=CONFIG["disp_w"],
            height=CONFIG["disp_h"],
            to_ide=to_ide,
        )
    print("[STAGE] 3/4 MediaManager.init()...")
    MediaManager.init()
    if sensor is not None:
        sensor.run()
        # 预热 10 帧，等待 GC2093 自动曝光与白平衡收敛稳定
        for _ in range(10):
            img_warm = sensor.snapshot()
            del img_warm
        gc.collect()
    else:
        print("[WARN] CSI0/1/2 未检测到摄像头模组，切换为板端仿真图像流（ST7701 + KPU 仍实机运行）")

    return sensor, key0, key1, key2, led_r, led_b, beep


def _make_board_sim_frame(frame_idx, img=None):
    """未接 CSI 摄像头时在板端生成的 640x480 RGB565 测试图像，保证 ST7701 与 KPU 可持续联调。"""
    if img is None:
        img = image.Image(CONFIG["disp_w"], CONFIG["disp_h"], image.RGB565)
    img.draw_rectangle(0, 0, CONFIG["disp_w"], CONFIG["disp_h"], color=(216, 224, 234), fill=True)
    phase = (frame_idx // 30) % 4
    ox = 104 + (8 if phase == 1 else 0)
    oy = 120
    img.draw_rectangle(ox, oy, 240, 240, color=(38, 44, 56), fill=True)
    img.draw_circle(ox + 120, oy + 120, 44, color=(216, 224, 234), fill=True)
    if phase == 2:
        # 周期性注入右上缺角缺陷触发 NG 定位、红框、KPU 与串口存档联调
        img.draw_rectangle(ox + 206, oy, 34, 34, color=(216, 224, 234), fill=True)
    elif phase == 3:
        # 周期性注入边缘浅色划痕测试语义区域
        img.draw_line(ox + 45, oy + 70, ox + 190, oy + 165, color=(190, 198, 210), thickness=3)
    return img


class PLCTrigger:
    """非阻塞工业 PLC 光耦剔除/放行/运行心跳 GPIO 输出驱动（引脚不可用时安全静默降级）。"""

    def __init__(self):
        self.ready = False
        self.enabled = False
        self.ng_pin = None
        self.ok_pin = None
        self.hb_pin = None
        self.off_ms = 0
        try:
            fpioa = FPIOA()
            fpioa.set_function(CONFIG["plc_ng_pin"], getattr(FPIOA, "GPIO" + str(CONFIG["plc_ng_pin"])))
            fpioa.set_function(CONFIG["plc_ok_pin"], getattr(FPIOA, "GPIO" + str(CONFIG["plc_ok_pin"])))
            fpioa.set_function(CONFIG["plc_hb_pin"], getattr(FPIOA, "GPIO" + str(CONFIG["plc_hb_pin"])))
            self.ng_pin = Pin(CONFIG["plc_ng_pin"], Pin.OUT, pull=Pin.PULL_NONE, drive=7)
            self.ok_pin = Pin(CONFIG["plc_ok_pin"], Pin.OUT, pull=Pin.PULL_NONE, drive=7)
            self.hb_pin = Pin(CONFIG["plc_hb_pin"], Pin.OUT, pull=Pin.PULL_NONE, drive=7)
            self.ng_pin.value(0)
            self.ok_pin.value(0)
            self.hb_pin.value(0)
            self.ready = True
        except Exception:
            self.ready = False

    def trigger(self, is_ok):
        if not (self.ready and self.enabled):
            return
        try:
            self.ok_pin.value(1 if is_ok else 0)
            self.ng_pin.value(0 if is_ok else 1)
            self.off_ms = time.ticks_add(time.ticks_ms(), CONFIG["plc_pulse_ms"])
        except Exception:
            pass

    def test_pulse(self):
        if not self.ready:
            return False
        try:
            self.ng_pin.value(1)
            self.ok_pin.value(0)
            self.off_ms = time.ticks_add(time.ticks_ms(), CONFIG["plc_pulse_ms"])
            return True
        except Exception:
            return False

    def update(self):
        if not self.ready or self.off_ms == 0:
            return
        if time.ticks_diff(time.ticks_ms(), self.off_ms) >= 0:
            try:
                self.ng_pin.value(0)
                self.ok_pin.value(0)
            except Exception:
                pass
            self.off_ms = 0

    def heartbeat(self, flag):
        if self.ready and self.hb_pin is not None:
            try:
                self.hb_pin.value(1 if flag else 0)
            except Exception:
                pass

    def release(self):
        try:
            if self.ng_pin is not None:
                self.ng_pin.value(0)
            if self.ok_pin is not None:
                self.ok_pin.value(0)
            if self.hb_pin is not None:
                self.hb_pin.value(0)
        except Exception:
            pass


class KPUHybridClassifier:
    """
    K230 KPU (nncase_runtime) 多引擎端侧复检器：
      - TRITASK 模式: 支持单输出二分类与三输出 [logits(1,2), subtype_logits(1,5), anomaly_map(1,1,28,28)]
      - PATCHCORE 模式: 免训练加载 patchcore_feat.kmodel，KEY0 现场注册原型库实现任意零件无监督自学习
      - 支持 Sensor.CHN1 零拷贝硬件直通，内存受限时自动安全回退单通道灰度路径
    """

    SUBTYPES = ("GOOD", "BENT", "COLOR", "FLIP", "SCRATCH", "CAT5")
    DOMAINS16 = (
        "BOTTLE", "CABLE", "CAPSULE", "CARPET", "GRID",
        "HAZELNUT", "LEATHER", "METAL_NUT", "PILL", "SCREW",
        "TILE", "TOOTHBRUSH", "TRANSISTOR", "WOOD", "ZIPPER", "KOLEKTOR",
    )
    # WSL2 nncase 2.9.0 INT8 (759 frames) 标定出的 16 域融合系数与阈值:
    # fused = alpha * p_ng + (1 - alpha) * max_map_v < thresh
    UNI16_DOMAIN_ALPHA = (1.0, 1.0, 0.35, 0.35, 0.5, 1.0, 1.0, 0.35, 0.65, 0.5, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    UNI16_DOMAIN_THRESH = (0.83, 0.76, 0.21, 0.5, 0.49, 0.5, 0.5, 0.3, 0.54, 0.6, 0.5, 0.5, 0.54, 0.5, 0.5, 0.55)

    def __init__(self, kmodel_path, pcore_path=None):
        self.tritask_path = kmodel_path
        self.pcore_path = pcore_path or CONFIG["patchcore_kmodel_path"]
        self.model_paths = {
            "tritask": self.tritask_path,
            "uni16": CONFIG["uni16_kmodel_path"],
            "custom": CONFIG["custom_kmodel_path"],
            "pcore": self.pcore_path,
        }
        self.active_model_key = "tritask"
        self.mode = "TRITASK"
        self.ready = False
        self.enabled = False
        self.kpu = None
        self.nn = None
        self.np = None
        self.ai2d_builder = None
        self.ai2d_out_np = None
        self.ai2d_out_tensor = None
        self.ai2d_roi_key = None
        self.in_c = 3
        self.in_h = 224
        self.in_w = 224
        self.fast_chn_active = False
        self.sensor_ref = None
        self.pcore_bank = None
        self.pcore_frames = 0
        self.last_err = ""
        self._load_model(self.tritask_path)

    def _safe_clip(self, arr, lo, hi):
        np_mod = getattr(self, "np", None)
        if np_mod is not None:
            if hasattr(np_mod, "clip"):
                return np_mod.clip(arr, lo, hi)
            if hasattr(np_mod, "minimum") and hasattr(np_mod, "maximum"):
                return np_mod.minimum(np_mod.maximum(arr, lo), hi)
        return arr

    def _load_model(self, path):
        self.ready = False
        self.last_err = ""
        candidates = [path]
        if path.startswith("/sdcard/models/"):
            candidates.append("/data/models/" + path[len("/sdcard/models/"):])
        elif path.startswith("/data/models/"):
            candidates.append("/sdcard/models/" + path[len("/data/models/"):])
        try:
            import nncase_runtime as nn
            import ulab.numpy as np
            import uos
            chosen = None
            last_stat_err = None
            for cand in candidates:
                try:
                    uos.stat(cand)
                    chosen = cand
                    break
                except Exception as se:
                    last_stat_err = se
            if chosen is None:
                raise last_stat_err if last_stat_err is not None else OSError("model not found: " + str(path))
            self.nn = nn
            self.np = np
            if self.kpu is not None:
                del self.kpu
                self.kpu = None
            if self.ai2d_builder is not None:
                del self.ai2d_builder
                self.ai2d_builder = None
            self.ai2d_out_tensor = None
            self.ai2d_out_np = None
            gc.collect()
            if hasattr(nn, "shrink_memory_pool"):
                nn.shrink_memory_pool()
            self.kpu = nn.kpu()
            self.kpu.load_kmodel(chosen)
            self._parse_input_shape()
            self.ai2d_roi_key = None
            self.ready = True
            self.enabled = True
            return True
        except Exception as e:
            self.last_err = str(e)
            self.ready = False
            self.enabled = False
            return False

    def switch_model(self, model_key):
        key = str(model_key or "tritask").strip().lower()
        if key in ("patchcore", "pcore"):
            key = "pcore"
        if key not in self.model_paths:
            key = "tritask"
        target_mode = "PATCHCORE" if key == "pcore" else "TRITASK"
        if key == self.active_model_key and self.mode == target_mode and self.ready:
            return True
        path = self.model_paths[key]
        if self._load_model(path):
            self.active_model_key = key
            self.mode = target_mode
            return True
        if key != "tritask":
            self._load_model(self.tritask_path)
            self.active_model_key = "tritask"
            self.mode = "TRITASK"
        return False

    def switch_mode(self, mode):
        return self.switch_model("pcore" if mode == "PATCHCORE" else "tritask")

    def enable_fast_channel(self, sensor, enable=True):
        if not enable:
            self.fast_chn_active = False
            return False
        try:
            if hasattr(gc, "mem_free") and gc.mem_free() < 1200000:
                return False
            self.sensor_ref = sensor
            if hasattr(sensor, "set_framesize") and hasattr(sensor, "RGBP888"):
                sensor.set_framesize(w=self.in_w, h=self.in_h, chn=CAM_CHN_ID_1)
                sensor.set_pixformat(Sensor.RGBP888, chn=CAM_CHN_ID_1)
                self.fast_chn_active = True
                return True
        except Exception:
            self.fast_chn_active = False
        return False

    def clear_pcore(self):
        self.pcore_bank = None
        self.pcore_frames = 0
        gc.collect()

    def _parse_input_shape(self):
        try:
            desc = self.kpu.get_input_desc(0) if hasattr(self.kpu, "get_input_desc") else self.kpu.inputs_desc(0)
            shape = getattr(desc, "shape", None)
            if shape is None and isinstance(desc, dict):
                shape = desc.get("shape")
            if shape and len(shape) == 4:
                self.in_c = int(shape[1]) if int(shape[1]) in (1, 3) else 3
                self.in_h = max(32, int(shape[2]))
                self.in_w = max(32, int(shape[3]))
            elif isinstance(desc, dict) and desc.get("tensor_size"):
                tsize = int(desc["tensor_size"])
                if tsize == 50176:
                    self.in_c, self.in_h, self.in_w = 1, 224, 224
                else:
                    self.in_c, self.in_h, self.in_w = 3, 224, 224
        except Exception:
            self.in_c, self.in_h, self.in_w = 3, 224, 224

    def _ensure_ai2d(self, rw_s, rh_s):
        key = (self.in_c, rw_s, rh_s, self.in_w, self.in_h)
        if self.ai2d_builder is not None and self.ai2d_out_tensor is not None and self.ai2d_roi_key == key:
            return True
        try:
            nn = self.nn
            np = self.np
            if self.ai2d_builder is not None:
                del self.ai2d_builder
                self.ai2d_builder = None
            self.ai2d_out_tensor = None
            self.ai2d_out_np = None
            gc.collect()
            ai2d = nn.ai2d()
            ai2d.set_dtype(nn.ai2d_format.NCHW_FMT, nn.ai2d_format.NCHW_FMT, np.uint8, np.uint8)
            ai2d.set_resize_param(True, nn.interp_method.tf_bilinear, nn.interp_mode.half_pixel)
            self.ai2d_builder = ai2d.build([1, self.in_c, rh_s, rw_s], [1, self.in_c, self.in_h, self.in_w])
            self.ai2d_out_np = np.zeros((1, self.in_c, self.in_h, self.in_w), dtype=np.uint8)
            self.ai2d_out_tensor = nn.from_numpy(self.ai2d_out_np)
            self.ai2d_roi_key = key
            return True
        except Exception as e:
            self.last_err = str(e)
            self.ai2d_builder = None
            self.ai2d_out_tensor = None
            self.ai2d_out_np = None
            self.ai2d_roi_key = None
            return False

    def _resize_gray_fallback(self, roi_arr, dst_h, dst_w):
        np = self.np
        sh, sw = roi_arr.shape
        out = np.zeros((dst_h, dst_w), dtype=np.uint8)
        for y in range(dst_h):
            sy = (y * sh) // dst_h
            for x in range(dst_w):
                sx = (x * sw) // dst_w
                out[y, x] = roi_arr[sy, sx]
        return out

    def _extract_rgb_roi(self, raw_img, roi_full):
        """从 RGB565 全帧裁剪 ROI 并转为 (1, 3, rh, rw) NCHW uint8 数组，用完即刻释放临时缓冲。"""
        crop_rgb = None
        rgb_img = None
        try:
            rx, ry, rw, rh = roi_full
            crop_rgb = raw_img.copy(roi=(rx, ry, rw, rh))
            rgb_img = crop_rgb.to_rgb888()
            hwc = rgb_img.to_numpy_ref().reshape((rh, rw, 3))
            nchw = hwc.reshape((rh * rw, 3)).transpose().copy().reshape((1, 3, rh, rw))
            return nchw, rw, rh
        except Exception as e:
            self.last_err = str(e)
            return None, 0, 0
        finally:
            try:
                if rgb_img is not None:
                    del rgb_img
                if crop_rgb is not None:
                    del crop_rgb
            except Exception:
                pass

    def _set_input_from_sources(self, small_gray, roi_small, raw_img, roi_full):
        nn = self.nn
        np = self.np
        in_tensor = None
        fast_img = None
        try:
            if self.fast_chn_active and self.sensor_ref is not None and self.in_c == 3:
                try:
                    fast_img = self.sensor_ref.snapshot(chn=CAM_CHN_ID_1)
                    arr = fast_img.to_numpy_ref().reshape((1, 3, self.in_h, self.in_w))
                    in_tensor = nn.from_numpy(arr)
                    self.kpu.set_input_tensor(0, in_tensor)
                    return in_tensor, None
                except Exception:
                    self.fast_chn_active = False
                finally:
                    if fast_img is not None:
                        del fast_img

            in_arr = None
            src_w = 0
            src_h = 0
            if self.in_c == 3 and raw_img is not None and roi_full is not None:
                in_arr, src_w, src_h = self._extract_rgb_roi(raw_img, roi_full)

            if in_arr is not None and self._ensure_ai2d(src_w, src_h):
                try:
                    in_tensor = nn.from_numpy(in_arr)
                    self.ai2d_builder.run(in_tensor, self.ai2d_out_tensor)
                    self.kpu.set_input_tensor(0, self.ai2d_out_tensor)
                    if hasattr(in_tensor, "release"):
                        in_tensor.release()
                    del in_tensor
                    in_tensor = None
                    del in_arr
                    return None, None
                except Exception as e:
                    self.last_err = str(e)
                    if in_tensor is not None and hasattr(in_tensor, "release"):
                        in_tensor.release()
                    del in_tensor
                    in_tensor = None

            rx_s, ry_s, rw_s, rh_s = roi_small
            gray_np = small_gray.to_numpy_ref()
            roi_np = gray_np[ry_s:ry_s + rh_s, rx_s:rx_s + rw_s]
            if self._ensure_ai2d(rw_s, rh_s):
                try:
                    if self.in_c == 1:
                        in_arr = roi_np.reshape((1, 1, rh_s, rw_s)).copy()
                    else:
                        in_arr = np.zeros((1, 3, rh_s, rw_s), dtype=np.uint8)
                        in_arr[0, 0] = roi_np
                        in_arr[0, 1] = roi_np
                        in_arr[0, 2] = roi_np
                    in_tensor = nn.from_numpy(in_arr)
                    self.ai2d_builder.run(in_tensor, self.ai2d_out_tensor)
                    self.kpu.set_input_tensor(0, self.ai2d_out_tensor)
                    if hasattr(in_tensor, "release"):
                        in_tensor.release()
                    del in_tensor
                    in_tensor = None
                    del in_arr
                    return None, None
                except Exception as e:
                    self.last_err = str(e)
                    if in_tensor is not None and hasattr(in_tensor, "release"):
                        in_tensor.release()
                    del in_tensor
                    in_tensor = None

            resized = self._resize_gray_fallback(roi_np, self.in_h, self.in_w)
            if self.in_c == 1:
                in_arr = resized.reshape((1, 1, self.in_h, self.in_w))
            else:
                in_arr = np.zeros((1, 3, self.in_h, self.in_w), dtype=np.uint8)
                in_arr[0, 0] = resized
                in_arr[0, 1] = resized
                in_arr[0, 2] = resized
            in_tensor = nn.from_numpy(in_arr)
            self.kpu.set_input_tensor(0, in_tensor)
            return in_tensor, None
        except Exception:
            if in_tensor is not None and hasattr(in_tensor, "release"):
                in_tensor.release()
            del in_tensor
            raise

    def _extract_heat_boxes(self, grid_2d, roi_full, thresh, gh, gw):
        if roi_full is None:
            return [], 0.0
        rx, ry, rw, rh = roi_full
        cell_w = max(4, rw // gw)
        cell_h = max(4, rh // gh)
        visited = {}
        boxes = []
        max_score = 0.0
        for r in range(gh):
            for c in range(gw):
                v = float(grid_2d[r, c])
                if v > max_score:
                    max_score = v
        for r in range(gh):
            for c in range(gw):
                if (r, c) in visited or float(grid_2d[r, c]) < thresh:
                    continue
                stack = [(r, c)]
                visited[(r, c)] = True
                r0 = r1 = r
                c0 = c1 = c
                while stack:
                    cr, cc = stack.pop()
                    if cr < r0:
                        r0 = cr
                    if cr > r1:
                        r1 = cr
                    if cc < c0:
                        c0 = cc
                    if cc > c1:
                        c1 = cc
                    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nr, nc = cr + dr, cc + dc
                        if 0 <= nr < gh and 0 <= nc < gw and (nr, nc) not in visited:
                            if float(grid_2d[nr, nc]) >= thresh:
                                visited[(nr, nc)] = True
                                stack.append((nr, nc))
                bx = rx + c0 * cell_w
                by = ry + r0 * cell_h
                bw = max(12, (c1 - c0 + 1) * cell_w)
                bh = max(12, (r1 - r0 + 1) * cell_h)
                boxes.append((bx, by, bw, bh))
                if len(boxes) >= 4:
                    return boxes, max_score
        return boxes, max_score

    def _encode_heatmap_b64(self, grid_2d, gh, gw):
        """将 float 异常热图量化为 uint8 字节并转 Base64 (28x28 仅 784 B)，优先使用 ulab.numpy 向量化执行。"""
        try:
            np_mod = getattr(self, "np", None)
            if np_mod is not None:
                try:
                    arr = np_mod.array(grid_2d)
                    u8 = np_mod.array(self._safe_clip(arr * 255.0 + 0.5, 0.0, 255.0), dtype=np_mod.uint8)
                    raw = u8.tobytes() if hasattr(u8, "tobytes") else bytes(bytearray(u8.flatten()))
                    return ubinascii.b2a_base64(raw).decode("ascii").replace("\n", "").replace("\r", "")
                except Exception:
                    pass
            buf = bytearray(gh * gw)
            idx = 0
            for r in range(gh):
                for c in range(gw):
                    v = float(grid_2d[r, c])
                    if v < 0.0:
                        v = 0.0
                    elif v > 1.0:
                        v = 1.0
                    buf[idx] = int(v * 255.0 + 0.5)
                    idx += 1
            return ubinascii.b2a_base64(buf).decode("ascii").replace("\n", "").replace("\r", "")
        except Exception:
            return ""

    def _norm_patch_vecs(self, feat_3d):
        np = self.np
        c, h, w = feat_3d.shape
        vecs = feat_3d.reshape((c, h * w)).transpose()  # (H*W, C)
        norms = np.sqrt(np.sum(vecs * vecs, axis=1)).reshape((h * w, 1)) + 1e-6
        return vecs / norms, h, w

    def register_pcore_sample(self, small_gray, roi_small, raw_img=None, roi_full=None):
        if not self.ready or self.mode != "PATCHCORE" or small_gray is None:
            return False
        np = self.np
        in_tensor = None
        ai2d_tensor = None
        out_tensor = None
        try:
            in_tensor, ai2d_tensor = self._set_input_from_sources(small_gray, roi_small, raw_img, roi_full)
            self.kpu.run()
            out_tensor = self.kpu.get_output_tensor(0)
            f3 = out_tensor.to_numpy()[0]
            vecs, _, _ = self._norm_patch_vecs(f3)
            # 每张图下采样保留约 48 个空间原型，最多 5 帧合计 <= 240 个 (< 31 KB)
            stride = max(1, vecs.shape[0] // 48)
            sub_vecs = vecs[::stride]
            if self.pcore_bank is None:
                self.pcore_bank = sub_vecs
            else:
                self.pcore_bank = np.concatenate((self.pcore_bank, sub_vecs), axis=0)
            if self.pcore_bank.shape[0] > CONFIG["pcore_max_protos"]:
                s2 = max(1, self.pcore_bank.shape[0] // CONFIG["pcore_max_protos"])
                self.pcore_bank = self.pcore_bank[::s2][:CONFIG["pcore_max_protos"]]
            self.pcore_frames += 1
            return True
        except Exception as e:
            self.last_err = str(e)
            return False
        finally:
            try:
                if out_tensor is not None and hasattr(out_tensor, "release"):
                    out_tensor.release()
                if ai2d_tensor is not None and hasattr(ai2d_tensor, "release"):
                    ai2d_tensor.release()
                if in_tensor is not None and hasattr(in_tensor, "release"):
                    in_tensor.release()
            except Exception:
                pass
            del out_tensor, ai2d_tensor, in_tensor
            gc.collect()

    def infer(self, small_gray, roi_small, raw_img=None, roi_full=None):
        """执行端侧 KPU 推理（兼容旧单路、新三合一与 PatchCore-Lite 无监督模式）。"""
        empty = {
            "ai_ok": True, "ai_label": "GEO_ONLY", "ai_subtype": "NONE",
            "ai_conf": 0.0, "anomaly_score": 0.0, "ai_ms": 0.0,
            "ai_mode": self.mode, "heat_boxes": [],
            "heatmap_shape": [], "heatmap_b64": "",
        }
        if not (self.ready and self.enabled) or small_gray is None:
            return empty

        t0 = time.ticks_ms()
        np = self.np
        in_tensor = None
        ai2d_tensor = None
        out0 = out1 = out2 = None
        try:
            in_tensor, ai2d_tensor = self._set_input_from_sources(small_gray, roi_small, raw_img, roi_full)
            self.kpu.run()

            if self.mode == "PATCHCORE":
                out0 = self.kpu.get_output_tensor(0)
                if self.pcore_bank is None:
                    return {
                        "ai_ok": True, "ai_label": "PCORE_WAIT", "ai_subtype": "NO_BANK",
                        "ai_conf": 0.0, "anomaly_score": 0.0,
                        "ai_ms": float(time.ticks_diff(time.ticks_ms(), t0)),
                        "ai_mode": "PATCHCORE", "heat_boxes": [],
                        "heatmap_shape": [], "heatmap_b64": "",
                    }
                f3 = out0.to_numpy()[0]
                vecs, gh, gw = self._norm_patch_vecs(f3)
                sim = np.dot(vecs, self.pcore_bank.transpose())
                dists = 1.0 - np.max(sim, axis=1)
                sorted_d = np.sort(dists)
                top_score = float(np.mean(sorted_d[-5:])) if sorted_d.size >= 5 else float(np.max(dists))
                dists_2d = dists.reshape((gh, gw))
                heat_boxes, _ = self._extract_heat_boxes(dists_2d, roi_full, CONFIG["pcore_thresh"], gh, gw)
                hm_b64 = self._encode_heatmap_b64(dists_2d, gh, gw)
                ai_ok = top_score < CONFIG["pcore_thresh"]
                return {
                    "ai_ok": ai_ok,
                    "ai_label": "PCORE_OK" if ai_ok else "PCORE_NG",
                    "ai_subtype": "NORMAL" if ai_ok else "ANOMALY",
                    "ai_conf": min(0.99, max(0.5, 1.0 - top_score if ai_ok else min(1.0, top_score * 1.5))),
                    "anomaly_score": top_score,
                    "ai_ms": float(time.ticks_diff(time.ticks_ms(), t0)),
                    "ai_mode": "PATCHCORE",
                    "heat_boxes": heat_boxes,
                    "heatmap_shape": [gh, gw],
                    "heatmap_b64": hm_b64,
                }

            out0 = self.kpu.get_output_tensor(0)
            logits = out0.to_numpy().flatten()
            if len(logits) >= 2:
                m = float(max(logits[0], logits[1]))
                e0 = math.exp(float(logits[0]) - m)
                e1 = math.exp(float(logits[1]) - m)
                ng_prob = e1 / max(1e-6, e0 + e1)
            elif len(logits) == 1:
                v = max(-20.0, min(20.0, float(logits[0])))
                ng_prob = 1.0 / (1.0 + math.exp(-v))
            else:
                ng_prob = 0.0

            ai_ok = ng_prob < CONFIG["ai_ng_thresh"]
            ai_label = "AI_PASS" if ai_ok else "AI_NG"
            ai_conf = (1.0 - ng_prob) if ai_ok else ng_prob
            ai_subtype = "GOOD" if ai_ok else "NG"
            anomaly_score = ng_prob
            heat_boxes = []
            heatmap_shape = []
            heatmap_b64 = ""

            n_out = self.kpu.outputs_size() if hasattr(self.kpu, "outputs_size") else 1
            if n_out >= 3:
                out1 = self.kpu.get_output_tensor(1)
                sub_logits = out1.to_numpy().flatten()
                best_i = 0
                best_v = -1e9
                for idx in range(len(sub_logits)):
                    if float(sub_logits[idx]) > best_v:
                        best_v = float(sub_logits[idx])
                        best_i = idx
                is_uni16 = (len(sub_logits) == 16 and best_i < len(self.DOMAINS16))
                if is_uni16:
                    ai_subtype = self.DOMAINS16[best_i]
                elif len(sub_logits) == 2:
                    ai_subtype = "GOOD" if best_i == 0 else "DEFECT"
                elif best_i < len(self.SUBTYPES):
                    ai_subtype = self.SUBTYPES[best_i]
                else:
                    ai_subtype = "SUB_{}".format(best_i)

                out2 = self.kpu.get_output_tensor(2)
                raw_map = out2.to_numpy()
                mh, mw = raw_map.shape[-2], raw_map.shape[-1]
                raw_2d = raw_map.reshape((mh, mw))
                prob_2d = 1.0 / (1.0 + np.exp(-self._safe_clip(raw_2d, -12.0, 12.0)))
                heat_boxes, max_map_v = self._extract_heat_boxes(prob_2d, roi_full, CONFIG["ai_map_thresh"], mh, mw)
                heatmap_shape = [mh, mw]
                heatmap_b64 = self._encode_heatmap_b64(prob_2d, mh, mw)
                anomaly_score = max_map_v

                if is_uni16 or self.active_model_key == "uni16":
                    dom_idx = best_i if best_i < len(self.UNI16_DOMAIN_THRESH) else 0
                    alpha = self.UNI16_DOMAIN_ALPHA[dom_idx]
                    tau = self.UNI16_DOMAIN_THRESH[dom_idx]
                    fused = alpha * ng_prob + (1.0 - alpha) * float(max_map_v)
                    ai_ok = fused < tau
                    ai_label = "AI_PASS" if ai_ok else "AI_NG"
                    ai_conf = min(0.999, max(0.5, (1.0 - fused) if ai_ok else fused))

            return {
                "ai_ok": ai_ok, "ai_label": ai_label, "ai_subtype": ai_subtype,
                "ai_conf": ai_conf, "anomaly_score": anomaly_score,
                "ai_ms": float(time.ticks_diff(time.ticks_ms(), t0)),
                "ai_mode": self.active_model_key.upper() if n_out >= 3 else "BINARY",
                "heat_boxes": heat_boxes,
                "heatmap_shape": heatmap_shape,
                "heatmap_b64": heatmap_b64,
            }
        except Exception as e:
            self.last_err = str(e)
            empty["ai_label"] = "AI_SKIP"
            return empty
        finally:
            for t in (out2, out1, out0, ai2d_tensor, in_tensor):
                try:
                    if t is not None and hasattr(t, "release"):
                        t.release()
                except Exception:
                    pass
            del out2, out1, out0, ai2d_tensor, in_tensor
            gc.collect()

    def release(self):
        try:
            self.fast_chn_active = False
            self.pcore_bank = None
            if self.kpu is not None:
                del self.kpu
                self.kpu = None
            if self.ai2d_builder is not None:
                del self.ai2d_builder
                self.ai2d_builder = None
            self.ai2d_out_tensor = None
            self.ai2d_out_np = None
            gc.collect()
            if self.nn is not None and hasattr(self.nn, "shrink_memory_pool"):
                self.nn.shrink_memory_pool()
        except Exception:
            pass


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


def normalize_angle_diff(cur_deg, tpl_deg):
    """将二阶矩主轴角差规范化到 [-90, 90) 度。"""
    return ((float(cur_deg) - float(tpl_deg) + 90.0) % 180.0) - 90.0


def make_centered_gray(small_gray, cx_s, cy_s, bg_val, rot_deg=0.0):
    """在 320x240 small_gray 上执行质心平移至图像中心 (160, 120) 及可选 2D 旋转对齐。"""
    w = small_gray.width()
    h = small_gray.height()
    tx = (w // 2) - int(cx_s)
    ty = (h // 2) - int(cy_s)
    aligned = small_gray.copy()
    aligned.draw_rectangle(0, 0, w, h, color=int(bg_val), fill=True)
    aligned.draw_image(small_gray, tx, ty)
    if abs(rot_deg) >= CONFIG["align_min_angle_deg"] and hasattr(aligned, "rotation_corr"):
        try:
            aligned.rotation_corr(z_rotation=float(rot_deg))
        except Exception:
            pass
    return aligned


def map_rect_from_centered(dx, dy, dw, dh, cx_s, cy_s, rot_deg, w_s=320, h_s=240):
    """将规范化中心坐标 (160, 120) 下检出的缺陷框映射回 small_gray 坐标。"""
    mid_x = w_s * 0.5
    mid_y = h_s * 0.5
    rad = math.radians(-float(rot_deg))
    c_val = math.cos(rad)
    s_val = math.sin(rad)
    corners = [(dx, dy), (dx + dw, dy), (dx, dy + dh), (dx + dw, dy + dh)]
    xs = []
    ys = []
    for px, py in corners:
        rx = px - mid_x
        ry = py - mid_y
        ox = cx_s + rx * c_val - ry * s_val
        oy = cy_s + rx * s_val + ry * c_val
        xs.append(ox)
        ys.append(oy)
    x0 = max(0, int(min(xs)))
    y0 = max(0, int(min(ys)))
    x1 = min(w_s - 1, int(max(xs)))
    y1 = min(h_s - 1, int(max(ys)))
    return x0, y0, max(4, x1 - x0), max(4, y1 - y0)


def _angle_diff_180(a_deg, b_deg):
    d = abs(float(a_deg) - float(b_deg)) % 180.0
    return 180.0 - d if d > 90.0 else d


def compute_edge_straightness(small_gray, roi_small, seg_lines, div=2):
    """
    融合霍夫直线检测 (find_lines) 与局部线性段 (find_line_segments) 计算物理边缘直线度误差 (px)。
    对每条拟合参考直线，统计共线邻近局部线段端点的最大正交偏离/弓高残差；
    若硬件图像未产出霍夫参考线，则回退至共线聚簇主轴的端点最大正交残差。
    """
    if not seg_lines:
        return 0.0

    ref_axes = []
    if small_gray is not None and hasattr(small_gray, "find_lines"):
        try:
            hough_lines = small_gray.find_lines(
                roi=roi_small, threshold=1100, theta_margin=25, rho_margin=25
            )
            for rl in hough_lines or []:
                if hasattr(rl, "line"):
                    x1, y1, x2, y2 = rl.line()
                else:
                    x1, y1, x2, y2 = rl[0], rl[1], rl[2], rl[3]
                x1, y1, x2, y2 = float(x1 * div), float(y1 * div), float(x2 * div), float(y2 * div)
                dx = x2 - x1
                dy = y2 - y1
                llen = math.sqrt((dx) * (dx) + (dy) * (dy))
                if llen >= 1e-3:
                    ang = (math.degrees(math.atan2(dy, dx)) + 180.0) % 180.0
                    nx, ny = -dy / llen, dx / llen
                    ref_axes.append((x1, y1, nx, ny, ang))
        except Exception:
            ref_axes = []

    seg_infos = []
    for x1, y1, x2, y2 in seg_lines:
        dx = float(x2 - x1)
        dy = float(y2 - y1)
        llen = math.sqrt((dx) * (dx) + (dy) * (dy))
        if llen < 4.0:
            continue
        ang = (math.degrees(math.atan2(dy, dx)) + 180.0) % 180.0
        mx = 0.5 * (x1 + x2)
        my = 0.5 * (y1 + y2)
        tx, ty = dx / llen, dy / llen
        seg_infos.append((float(x1), float(y1), float(x2), float(y2), mx, my, -ty, tx, tx, ty, ang, llen))

    if not seg_infos:
        return 0.0

    def _proj_span(s, x0, y0, tx0, ty0):
        t1 = (s[0] - x0) * tx0 + (s[1] - y0) * ty0
        t2 = (s[2] - x0) * tx0 + (s[3] - y0) * ty0
        return (t1, t2) if t1 <= t2 else (t2, t1)

    def _no_heavy_overlap(s, cluster, x0, y0, tx0, ty0):
        a0, a1 = _proj_span(s, x0, y0, tx0, ty0)
        la = max(1.0, a1 - a0)
        for c in cluster:
            b0, b1 = _proj_span(c, x0, y0, tx0, ty0)
            ov = min(a1, b1) - max(a0, b0)
            if ov > 0.35 * min(la, max(1.0, b1 - b0)):
                return False
        return True

    # 若无霍夫线，基于最长的代表性线段作为共线聚类主轴
    if not ref_axes:
        used = [False] * len(seg_infos)
        order = sorted(range(len(seg_infos)), key=lambda i: seg_infos[i][11], reverse=True)
        for idx in order:
            if used[idx]:
                continue
            sx1, sy1, _, _, _, _, nx, ny, tx, ty, ang, _ = seg_infos[idx]
            ref_axes.append((sx1, sy1, nx, ny, ang))
            used[idx] = True
            c_seed = [seg_infos[idx]]
            for j in order:
                if used[j]:
                    continue
                if _angle_diff_180(ang, seg_infos[j][10]) <= 14.0:
                    d_mid = abs((seg_infos[j][4] - sx1) * nx + (seg_infos[j][5] - sy1) * ny)
                    if d_mid <= 12.0 and _no_heavy_overlap(seg_infos[j], c_seed, sx1, sy1, tx, ty):
                        c_seed.append(seg_infos[j])
                        used[j] = True

    max_err = 0.0
    for x0, y0, nx, ny, ang in ref_axes:
        tx0, ty0 = ny, -nx
        cands = []
        for s in seg_infos:
            if _angle_diff_180(ang, s[10]) <= 14.0:
                d_mid = abs((s[4] - x0) * nx + (s[5] - y0) * ny)
                if d_mid <= 12.0:
                    cands.append((d_mid, -s[11], s))
        cands.sort(key=lambda item: (round(item[0], 2), item[1]))
        cluster = []
        for _, _, s in cands:
            if _no_heavy_overlap(s, cluster, x0, y0, tx0, ty0):
                cluster.append(s)
        if not cluster:
            continue
        dists = []
        for s in cluster:
            dists.append((s[0] - x0) * nx + (s[1] - y0) * ny)
            dists.append((s[2] - x0) * nx + (s[3] - y0) * ny)
        # 若有多段共线且沿切向接续，测正交偏置跨度或最大正交绝对残差
        span = max(dists) - min(dists)
        abs_dev = max(abs(d) for d in dists)
        edge_err = max(abs_dev, 0.5 * span) if len(cluster) == 1 else max(span, abs_dev)
        if edge_err > max_err:
            max_err = edge_err

    return round(min(99.9, max(0.0, max_err)), 2)


def analyze_small_roi(small_gray, tpl_small, tpl_meta, roi, light_comp, align_enabled=True):
    rx, ry, rw, rh = roi
    div = CONFIG["pool_div"]
    roi_small = (rx // div, ry // div, rw // div, rh // div)
    bg_med = int(small_gray.get_statistics(roi=roi_small).median())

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
    straightness = compute_edge_straightness(small_gray, roi_small, seg_lines, div) if main_blob is not None else 0.0

    area = 0
    perim = 0
    circularity = 0.0
    aspect = 0.0
    bbox = None
    cx, cy = 0, 0
    cx_s, cy_s = 160, 120
    angle_deg = 0.0
    pose_dx, pose_dy, pose_deg = 0, 0, 0.0

    if main_blob is not None:
        area = main_blob.pixels() * div * div
        bx, by, bw, bh = main_blob.rect()
        bbox = (bx * div, by * div, bw * div, bh * div)
        cx_s = main_blob.cx()
        cy_s = main_blob.cy()
        cx = cx_s * div
        cy = cy_s * div

        if hasattr(main_blob, "rotation_deg"):
            try:
                angle_deg = float(main_blob.rotation_deg())
            except Exception:
                angle_deg = 0.0

        # 优先采用最小外接旋转矩形边长计算旋转不变长宽比
        aspect = max(bw, bh) / float(max(1, min(bw, bh)))
        if hasattr(main_blob, "min_corners"):
            try:
                mc = main_blob.min_corners()
                if mc and len(mc) == 4:
                    dx1, dy1 = mc[1][0] - mc[0][0], mc[1][1] - mc[0][1]
                    dx2, dy2 = mc[2][0] - mc[1][0], mc[2][1] - mc[1][1]
                    e1 = math.sqrt((dx1) * (dx1) + (dy1) * (dy1))
                    e2 = math.sqrt((dx2) * (dx2) + (dy2) * (dy2))
                    if min(e1, e2) >= 2.0:
                        aspect = max(e1, e2) / min(e1, e2)
            except Exception:
                pass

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

        if tpl_meta is not None and "cx_s" in tpl_meta:
            pose_dx = (cx_s - int(tpl_meta["cx_s"])) * div
            pose_dy = (cy_s - int(tpl_meta["cy_s"])) * div
            pose_deg = normalize_angle_diff(angle_deg, tpl_meta.get("angle_deg", 0.0))

    # 模板差分缺料定位（最小差分门控：仅当对齐严格降低差异像素时才采纳旋转/平移，避免缺角歪斜误触发旋转）
    defect_rects = []
    if tpl_small is not None and main_blob is not None:
        rot_used = 0.0
        ref_cx_s, ref_cy_s = cx_s, cy_s
        if align_enabled and tpl_meta is not None and "cx_s" in tpl_meta:
            diff_roi = (16, 16, 288, 208)
            tpl_cx_s = int(tpl_meta["cx_s"])
            tpl_cy_s = int(tpl_meta["cy_s"])
            raw_img_d = make_centered_gray(small_gray, tpl_cx_s, tpl_cy_s, bg_med, rot_deg=0.0)
            raw_img_d.difference(tpl_small)
            raw_img_d.binary([(CONFIG["diff_thresh"], 255)])
            raw_img_d.erode(1)
            raw_score = raw_img_d.get_statistics(roi=diff_roi).mean()

            dtheta = normalize_angle_diff(angle_deg, tpl_meta.get("angle_deg", 0.0))
            rot_cand = -dtheta if (aspect >= CONFIG["align_min_aspect"] and abs(dtheta) >= CONFIG["align_min_angle_deg"]) else 0.0
            need_align = (abs(cx_s - tpl_cx_s) >= 2) or (abs(cy_s - tpl_cy_s) >= 2) or (rot_cand != 0.0)
            if need_align:
                aligned_img_d = make_centered_gray(small_gray, cx_s, cy_s, bg_med, rot_deg=rot_cand)
                aligned_img_d.difference(tpl_small)
                aligned_img_d.binary([(CONFIG["diff_thresh"], 255)])
                aligned_img_d.erode(1)
                aligned_score = aligned_img_d.get_statistics(roi=diff_roi).mean()
                if aligned_score < raw_score * 0.85:
                    del raw_img_d
                    diff_img = aligned_img_d
                    ref_cx_s, ref_cy_s = cx_s, cy_s
                    rot_used = rot_cand
                else:
                    del aligned_img_d
                    diff_img = raw_img_d
                    ref_cx_s, ref_cy_s = tpl_cx_s, tpl_cy_s
                    rot_used = 0.0
                    pose_dx = 0
                    pose_dy = 0
                    pose_deg = 0.0
                gc.collect()
            else:
                diff_img = raw_img_d
                ref_cx_s, ref_cy_s = tpl_cx_s, tpl_cy_s
        elif tpl_meta is not None and "cx_s" in tpl_meta:
            ref_cx_s = int(tpl_meta["cx_s"])
            ref_cy_s = int(tpl_meta["cy_s"])
            diff_img = make_centered_gray(small_gray, ref_cx_s, ref_cy_s, bg_med, rot_deg=0.0)
            diff_roi = (16, 16, 288, 208)
            diff_img.difference(tpl_small)
            diff_img.binary([(CONFIG["diff_thresh"], 255)])
            diff_img.erode(1)
        else:
            diff_img = small_gray.copy()
            diff_roi = roi_small
            diff_img.difference(tpl_small)
            diff_img.binary([(CONFIG["diff_thresh"], 255)])
            diff_img.erode(1)

        diff_blobs = diff_img.find_blobs(
            [(128, 255)],
            roi=diff_roi,
            pixels_threshold=CONFIG["min_defect_pixels_small"],
            area_threshold=CONFIG["min_defect_pixels_small"],
            merge=True,
            margin=6,
        )
        for b in diff_blobs:
            dx, dy, dw, dh = b.rect()
            if tpl_meta is not None and "cx_s" in tpl_meta:
                mx, my, mw, mh = map_rect_from_centered(
                    dx, dy, dw, dh, ref_cx_s, ref_cy_s, rot_used,
                    small_gray.width(), small_gray.height()
                )
                defect_rects.append((mx * div, my * div, mw * div, mh * div))
            else:
                defect_rects.append((dx * div, dy * div, dw * div, dh * div))
        del diff_img
        gc.collect()

    return {
        "has_part": main_blob is not None,
        "bbox": bbox,
        "cx": cx,
        "cy": cy,
        "cx_s": cx_s,
        "cy_s": cy_s,
        "angle_deg": angle_deg,
        "bg_med": bg_med,
        "pose_dx": pose_dx,
        "pose_dy": pose_dy,
        "pose_deg": pose_deg,
        "area": area,
        "perim": perim,
        "circularity": circularity,
        "aspect": aspect,
        "seg_lines": seg_lines,
        "seg_cnt": len(seg_lines),
        "straightness": straightness,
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
    if len(feats.get("defect_rects", [])) > 0:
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
    if float(feats.get("straightness", 0.0)) - float(tpl_meta.get("straightness", 0.0)) > CONFIG.get("tol_straightness_px", 8.0):
        return False, "STRAIGHT_NG"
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
    cycle_ms, throughput, light_comp, last_code, ok_cnt, ng_cnt, io_err,
    align_enabled=True, ai_res=None, storage_mode="PC_STREAM"
):
    if ai_res is None:
        ai_res = {}
    ai_label = str(ai_res.get("ai_label", "GEO_ONLY"))
    ai_subtype = str(ai_res.get("ai_subtype", "NONE"))
    ai_conf = float(ai_res.get("ai_conf", 0.0))
    ai_boxes = ai_res.get("heat_boxes", [])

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

    for (hx, hy, hw, hh) in ai_boxes:
        disp_img.draw_rectangle(hx, hy, hw, hh, color=(255, 130, 25), thickness=2)
        disp_img.draw_rectangle(hx, max(48, hy - 18), 84, 17, color=(234, 88, 12), fill=True)
        disp_img.draw_string_advanced(hx + 3, max(49, hy - 17), 14, "AI:{}".format(ai_subtype), color=(255, 255, 255))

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

    disp_img.draw_string_advanced(px + 10, 210, 15, "棱边: {} / 标{}".format(feats["seg_cnt"], t_seg), color=(230, 235, 245))
    _draw_metric_bar(disp_img, px + 10, 230, 170, 6, feats["seg_cnt"] - t_seg, CONFIG["tol_seg_count_diff"])

    str_val = float(feats.get("straightness", 0.0))
    disp_img.draw_string_advanced(px + 10, 242, 15, "直度:{:.1f}px (≤{:.1f})".format(str_val, CONFIG["tol_straightness_px"]), color=(230, 235, 245))
    _draw_metric_bar(disp_img, px + 10, 262, 170, 6, str_val, CONFIG["tol_straightness_px"])

    disp_img.draw_line(px + 8, 276, px + 182, 276, color=(48, 64, 90), thickness=1)
    tpl_str = "模板: 已标定" if tpl_meta else "模板: 待按KEY0"
    disp_img.draw_string_advanced(px + 10, 284, 15, tpl_str, color=(40, 225, 120) if tpl_meta else (255, 195, 40))

    lc_str = "光照:自适 配准:{}".format("开" if align_enabled else "关") if light_comp else "光照:固定 配准:{}".format("开" if align_enabled else "关")
    disp_img.draw_string_advanced(px + 10, 306, 15, lc_str, color=(0, 225, 255) if light_comp else (160, 165, 175))

    pose_str = "偏:{:+d},{:+d} {:.1f}d".format(int(feats.get("pose_dx", 0)), int(feats.get("pose_dy", 0)), float(feats.get("pose_deg", 0.0)))
    disp_img.draw_string_advanced(px + 10, 328, 15, pose_str, color=(185, 210, 245))

    total = ok_cnt + ng_cnt
    yield_rate = (ok_cnt * 100.0 / total) if total > 0 else 100.0
    disp_img.draw_string_advanced(px + 10, 350, 15, "OK:{} NG:{} {:.0f}%".format(ok_cnt, ng_cnt, yield_rate), color=(255, 225, 100))
    ai_str = "KPU:{}".format(
        ai_label if ai_conf <= 0 else "{}({}) {:.0f}%".format(ai_label, ai_subtype, ai_conf * 100.0)
    )
    disp_img.draw_string_advanced(px + 10, 372, 14, ai_str, color=(120, 235, 160) if ai_label in ("AI_PASS", "PCORE_OK") else (180, 195, 220))
    code_line = "存[{}]: {}".format("流" if storage_mode == "PC_STREAM" else ("环" if storage_mode == "SD_RING" else "断"), last_code)
    disp_img.draw_string_advanced(px + 10, 396, 15, code_line, color=(120, 230, 255))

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
def main(start_seq=1, host_connected=None, to_ide=True):
    if hasattr(os, "exitpoint") and hasattr(os, "EXITPOINT_ENABLE"):
        try:
            os.exitpoint(os.EXITPOINT_ENABLE)
        except Exception:
            pass
    sensor, key0, key1, key2, led_r, led_b, beep = init_hardware(to_ide=to_ide)
    sim_img = None
    if sensor is None:
        sim_img = image.Image(CONFIG["disp_w"], CONFIG["disp_h"], image.RGB565)
    archive = HostStreamArchive(start_seq=start_seq, host_connected=host_connected)
    ai_engine = KPUHybridClassifier(CONFIG["kmodel_path"], CONFIG["patchcore_kmodel_path"])
    print("[STAGE] 4/4 KPU ready=", ai_engine.ready, "mode=", ai_engine.mode, "err=", ai_engine.last_err)
    plc = PLCTrigger()
    tpl_slots = {"A": (None, None), "B": (None, None), "C": (None, None)}
    active_slot = "A"
    tpl_small = None
    tpl_meta = None

    light_comp = True
    align_enabled = CONFIG["align_enabled"]
    auto_count_mode = False
    beep_enabled = True
    beep_off_ms = 0
    part_armed = True
    stable_part_frames = 0
    frame_idx = 0
    preview_interval_ms = CONFIG["preview_interval_ms"]
    ai_cache = {
        "ai_ok": True, "ai_label": "GEO_ONLY", "ai_subtype": "NONE",
        "ai_conf": 0.0, "anomaly_score": 0.0, "ai_ms": 0.0,
        "ai_mode": ai_engine.mode, "heat_boxes": [],
        "heatmap_shape": [], "heatmap_b64": "",
    }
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
            poller.register(_py_sys.stdin, uselect.POLLIN)
        except Exception:
            poller = None

    def read_remote_cmd():
        if poller is None:
            return ""
        try:
            if poller.poll(0):
                return _py_sys.stdin.readline().strip()
        except Exception:
            pass
        return ""

    def on_timer(t):
        heartbeat_flag[0] = not heartbeat_flag[0]
        led_b.value(1 if heartbeat_flag[0] else 0)
        plc.heartbeat(heartbeat_flag[0])

    tim = Timer(-1)
    tim.init(period=1000, mode=Timer.PERIODIC, callback=on_timer)

    print("K230D 零件几何特征综合质检仪已启动（图片直接传回本机，不在板端存盘）...")
    print("请放入标准件后按 KEY0 采集模板！")

    try:
        while True:
            os.exitpoint()
            t_start = time.ticks_ms()

            raw_img = sensor.snapshot() if sensor is not None else _make_board_sim_frame(frame_idx, sim_img)
            if frame_idx == 0:
                print("[LOOP0] frame_ready")
            roi = CONFIG["roi"]
            remote_cmd = read_remote_cmd()
            if remote_cmd.startswith("CMD:"):
                archive.notify_host_cmd()
            key0_pressed = (key0.value() == 0) or (remote_cmd == "CMD:K0")

            small_gray = build_small_gray(raw_img, light_comp)
            feats = analyze_small_roi(small_gray, tpl_small, tpl_meta, roi, light_comp, align_enabled)
            if frame_idx == 0:
                print("[LOOP0] geo_ok has_part=", feats.get("has_part"))

            if key0_pressed:
                if key0.value() == 0:
                    time.sleep_ms(30)
                if (key0.value() == 0 or remote_cmd == "CMD:K0") and feats["has_part"]:
                    if ai_engine.mode == "PATCHCORE" and ai_engine.ready:
                        div = CONFIG["pool_div"]
                        roi_s = (roi[0] // div, roi[1] // div, roi[2] // div, roi[3] // div)
                        if ai_engine.register_pcore_sample(small_gray, roi_s, raw_img=raw_img, roi_full=roi):
                            print("PatchCore 现场自学习注册样本帧数:", ai_engine.pcore_frames)
                    tpl_meta = {
                        "area": feats["area"],
                        "perim": feats["perim"],
                        "circularity": feats["circularity"],
                        "aspect": feats["aspect"],
                        "seg_cnt": feats["seg_cnt"],
                        "straightness": feats.get("straightness", 0.0),
                        "cx_s": feats["cx_s"],
                        "cy_s": feats["cy_s"],
                        "angle_deg": feats["angle_deg"],
                        "bg_med": feats["bg_med"],
                    }
                    # 仅在内存中保留 76KB 规范化中心模板，不写入板载存储
                    if tpl_small is not None:
                        del tpl_small
                    gc.collect()
                    tpl_small = make_centered_gray(small_gray, feats["cx_s"], feats["cy_s"], feats["bg_med"], rot_deg=0.0)
                    tpl_slots[active_slot] = (tpl_small, tpl_meta)
                    last_ng_save_ms = time.ticks_ms()  # 标定后给予冷却，避免松手遮挡误抓拍
                    print("标准模板已更新 [槽位 {}]:".format(active_slot), tpl_meta)
                    wait_cnt = 0
                    while key0.value() == 0 and wait_cnt < 80:
                        time.sleep_ms(10)
                        wait_cnt += 1

            frame_idx += 1
            if ai_engine.enabled and ai_engine.ready and feats["has_part"]:
                if (frame_idx % max(1, CONFIG["ai_infer_interval"])) == 0:
                    div = CONFIG["pool_div"]
                    roi_small = (roi[0] // div, roi[1] // div, roi[2] // div, roi[3] // div)
                    ai_cache = ai_engine.infer(small_gray, roi_small, raw_img=raw_img, roi_full=roi)
            elif not ai_engine.enabled:
                ai_cache = {
                    "ai_ok": True, "ai_label": "GEO_ONLY", "ai_subtype": "NONE",
                    "ai_conf": 0.0, "anomaly_score": 0.0, "ai_ms": 0.0,
                    "ai_mode": ai_engine.mode, "heat_boxes": [],
                    "heatmap_shape": [], "heatmap_b64": "",
                }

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
            elif remote_cmd == "CMD:ALIGN_ON":
                align_enabled = True
                print("位姿配准: 开启")
            elif remote_cmd == "CMD:ALIGN_OFF":
                align_enabled = False
                print("位姿配准: 关闭")
            elif remote_cmd == "CMD:PCORE_ON":
                ok_sw = ai_engine.switch_mode("PATCHCORE")
                print("PatchCore 无监督自学习模式:", "已加载" if ok_sw else "未检测到 patchcore_feat.kmodel，保留三合一")
            elif remote_cmd == "CMD:PCORE_OFF":
                ai_engine.switch_model("tritask")
                print("AI 引擎切换回 TRITASK 模式")
            elif remote_cmd.startswith("CMD:MODEL:"):
                mkey = remote_cmd[10:].strip().lower()
                ok_sw = ai_engine.switch_model(mkey)
                print("热切换端侧模型:", mkey, "->", "成功" if ok_sw else "缺失目标模型，保留安全模型")
            elif remote_cmd == "CMD:PCORE_REG":
                if ai_engine.mode != "PATCHCORE":
                    ai_engine.switch_mode("PATCHCORE")
                div = CONFIG["pool_div"]
                roi_s = (roi[0] // div, roi[1] // div, roi[2] // div, roi[3] // div)
                ok_reg = ai_engine.register_pcore_sample(small_gray, roi_s, raw_img=raw_img, roi_full=roi)
                print("PatchCore 注册正常帧:", ai_engine.pcore_frames if ok_reg else "失败")
            elif remote_cmd == "CMD:PCORE_CLEAR":
                ai_engine.clear_pcore()
                print("PatchCore 原型库已清空")
            elif remote_cmd == "CMD:FAST_ON":
                ok_fast = ai_engine.enable_fast_channel(sensor, True)
                print("Sensor 硬件双通道直通:", "开启" if ok_fast else "硬件不支持或内存受限，保持安全模式")
            elif remote_cmd == "CMD:FAST_OFF":
                ai_engine.enable_fast_channel(sensor, False)
                print("Sensor 硬件双通道直通: 关闭")
            elif remote_cmd == "CMD:FPS_HIGH":
                preview_interval_ms = CONFIG["preview_fast_interval_ms"]
                print("高速投屏模式: 180ms")
            elif remote_cmd == "CMD:FPS_NORM":
                preview_interval_ms = CONFIG["preview_interval_ms"]
                print("标准投屏模式: 650ms")
            elif remote_cmd == "CMD:PLC_ON":
                plc.enabled = plc.ready
                print("PLC GPIO 剔除联动:", "开启" if plc.enabled else "引脚未就绪")
            elif remote_cmd == "CMD:PLC_OFF":
                plc.enabled = False
                print("PLC GPIO 剔除联动: 关闭")
            elif remote_cmd == "CMD:PLC_TEST":
                print("PLC 剔除测试脉冲:", "触发" if plc.test_pulse() else "未就绪")
            elif remote_cmd == "CMD:SD_SAVE_ON":
                archive.force_sd_save = True
                archive.disk_circuit_broken = False
                print("板端脱机环形留证: 强制开启", archive.archive_dir or "(无存储介质)")
            elif remote_cmd == "CMD:SD_SAVE_OFF":
                archive.force_sd_save = False
                print("板端脱机环形留证: 自动/联机零落盘")
            elif remote_cmd.startswith("CMD:TOL:"):
                try:
                    parts = remote_cmd[8:].split(",")
                    if len(parts) >= 4:
                        CONFIG["tol_area_ratio"] = float(parts[0])
                        CONFIG["tol_perim_ratio"] = float(parts[1])
                        CONFIG["tol_circularity_diff"] = float(parts[2])
                        CONFIG["diff_thresh"] = int(float(parts[3]))
                        if len(parts) >= 5:
                            CONFIG["tol_straightness_px"] = float(parts[4])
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
            ai_ok = bool(ai_cache.get("ai_ok", True))
            ai_label = str(ai_cache.get("ai_label", "GEO_ONLY"))
            ai_subtype = str(ai_cache.get("ai_subtype", "NONE"))
            ai_conf = float(ai_cache.get("ai_conf", 0.0))
            anomaly_score = float(ai_cache.get("anomaly_score", 0.0))
            ai_ms = float(ai_cache.get("ai_ms", 0.0))
            ai_mode = str(ai_cache.get("ai_mode", ai_engine.mode))
            ai_heat_boxes = ai_cache.get("heat_boxes", [])

            if is_ok and ai_engine.enabled and ai_engine.ready and not ai_ok:
                is_ok = False
                reason = "{}:{}".format(ai_label, ai_subtype) if ai_subtype not in ("NONE", "GOOD", "NORMAL") else ai_label
            led_r.value(0 if is_ok else 1)
            plc.update()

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
                "straightness": feats.get("straightness", 0.0),
                "defect_cnt": len(feats["defect_rects"]) + len(ai_heat_boxes),
                "cycle_ms": cycle_ms,
                "pose_dx": feats.get("pose_dx", 0),
                "pose_dy": feats.get("pose_dy", 0),
                "pose_deg": feats.get("pose_deg", 0.0),
                "ai_label": ai_label,
                "ai_conf": ai_conf,
                "ai_ms": ai_ms,
                "ai_subtype": ai_subtype,
                "anomaly_score": anomaly_score,
                "ai_mode": ai_mode,
                "ai_heat_boxes": ai_heat_boxes,
                "ai_heatmap_shape": ai_cache.get("heatmap_shape", []),
                "ai_heatmap_b64": str(ai_cache.get("heatmap_b64", "")),
            }

            overlay_results(
                raw_img, feats, tpl_meta, is_ok, reason,
                cycle_ms, throughput, light_comp, last_code, ok_cnt, ng_cnt, "",
                align_enabled, ai_cache, archive.mode_tag()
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
                plc.trigger(is_ok)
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
                    plc.trigger(False)
                    ng_cnt += 1
                    last_ng_save_ms = now_ms
                    last_reason_saved = reason
                    if beep is not None and beep_enabled:
                        beep.enable(True)
                        beep_off_ms = time.ticks_add(now_ms, 120)
            elif is_ok:
                last_reason_saved = ""

            # 定期发送 160x120 轻量投屏缩略图供网页端实时观看
            if frame_idx <= 1:
                print("[LOOP0] pre_preview")
            if time.ticks_diff(now_ms, last_preview_ms) >= preview_interval_ms:
                archive.send_preview_to_host(raw_img)
                last_preview_ms = now_ms

            if frame_idx <= 1:
                print("[LOOP0] pre_display")
            Display.show_image(raw_img)
            if frame_idx <= 1:
                print("[LOOP0] display_ok")
            if sensor is not None:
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
        try:
            ai_engine.release()
        except Exception:
            pass
        try:
            plc.release()
        except Exception:
            pass
        if sensor is not None and isinstance(sensor, Sensor):
            sensor.stop()
        Display.deinit()
        os.exitpoint(os.EXITPOINT_ENABLE_SLEEP)
        time.sleep_ms(100)
        MediaManager.deinit()


if __name__ == "__main__":
    main()
