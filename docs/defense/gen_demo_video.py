# -*- coding: utf-8 -*-
"""
DNK230D Dual-Pane Defense Demo Video & Storyboard Generator (Voiced + Subtitled)
================================================================================
Generates:
  1. x:\嵌入式\docs\defense\k230d_defense_demo.mp4 (1920x1080, 30fps, H.264 + AAC 44.1kHz)
  2. x:\嵌入式\docs\defense\demo_storyboard.png (16:7.2 high-DPI 2x4 storyboard)

Pipes raw RGB24 frames directly to ffmpeg stdin and muxes synchronized Mandarin TTS
narration WAV (no temp frame files; temp audio files deleted immediately after muxing).
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------------------
# Paths & Constants
# ---------------------------------------------------------------------------
ROOT_DIR = r"x:\嵌入式"
DEFENSE_DIR = os.path.join(ROOT_DIR, "docs", "defense")
SAMPLES_DIR = os.path.join(ROOT_DIR, "dataset_samples")
MVTEC_DIR = os.path.join(SAMPLES_DIR, "mvtec_metal_nut")
FIGURES_DIR = os.path.join(ROOT_DIR, "docs", "test_report", "figures")
HEATMAPS_JSON = os.path.join(ROOT_DIR, "web_showcase", "frontend", "public", "sim_heatmaps_3d.json")
FFMPEG_BIN = r"X:\EXE\ffmpeg\bin\ffmpeg.EXE"
FFPROBE_BIN = r"X:\EXE\ffmpeg\bin\ffprobe.EXE"

OUT_MP4 = os.path.join(DEFENSE_DIR, "k230d_defense_demo.mp4")
OUT_STORYBOARD = os.path.join(DEFENSE_DIR, "demo_storyboard.png")

W, H = 1920, 1080
FPS = 30
NUM_CH = 8
SAMPLE_RATE = 44100

# Blue-White Precision Metrology Palette (RGB)
C_BG = (244, 247, 252)         # #F4F7FC
C_WHITE = (255, 255, 255)      # #FFFFFF
C_BORDER = (203, 213, 225)     # #CBD5E1
C_BORDER_SOFT = (226, 232, 240)
C_BLUE = (29, 78, 216)         # #1D4ED8
C_BLUE_DARK = (30, 58, 138)    # #1E3A8A
C_BLUE_LIGHT = (239, 246, 255) # #EFF6FF
C_CYAN = (14, 165, 233)        # #0EA5E9
C_SLATE = (15, 23, 42)         # #0F172A
C_MUTED = (71, 85, 105)        # #475569
C_GREEN = (22, 163, 74)        # #16A34A
C_GREEN_BG = (220, 252, 231)
C_AMBER = (217, 119, 6)        # #D97706
C_AMBER_BG = (254, 243, 199)
C_RED = (220, 38, 38)          # #DC2626
C_RED_BG = (254, 226, 226)
C_ORANGE = (234, 88, 12)       # #EA580C

# ST7701 Dark Panel Colors
ST_BG = (15, 21, 32)
ST_TOP = (18, 24, 36)
ST_PANEL = (20, 27, 40)
ST_LINE = (55, 80, 115)

CHAPTER_TITLES = [
    ("Ch.1", "DNK230D 上电启动与 KEY0 模板标定"),
    ("Ch.2", "F2-2 极端光照补偿 (-65 ~ +65)"),
    ("Ch.3", "位姿无关主轴配准与 0.85x 门控"),
    ("Ch.4", "缺角定位 & 直线度 11.0px 剔除"),
    ("Ch.5", "K230 KPU TriTask INT8 复检"),
    ("Ch.6", "HybridSafeArchive 双模容错留证"),
    ("Ch.7", "Web ONNX WASM 推理与 3D 地形"),
    ("Ch.8", "26/26 全栈验收与 DIV=2 3x 加速"),
]

TTS_SCRIPTS = [
    "第一章：系统上电与模板标定。正点原子 K230D 采用全帧二乘二均值池化消除裁剪偏移，提取 Canny 轮廓与四条 LSD 棱边，可用堆内存稳定保持三点九兆。",
    "第二章：极端光照自适应补偿。基于感兴趣区域背景中位数与暗部极值动态解算二值化阈值，在负六十五至正六十五强弱光波动下，面积漂移小于百分之零点零四。",
    "第三章：位姿无关主轴配准。当零件发生平移与十四度旋转时，通过质心对齐与二阶矩主轴旋转配准，配合零点八五倍最小差分门控，稳定判定合格。",
    "第四章：缺料定位与物理直线度判废。模板差分精准框出缺角缺陷；新增边缘直线度算子抑制双倒角误报，检出十一像素折弯并触发 GPIO 四十二气阀剔除脉冲。",
    "第五章：端侧 KPU TriTask 深度学习复检。七百七十六千字节 INT8 模型单次前向识别金属表面划痕，输出二十八乘二十八异常热图，经九十二万波特率串口回传三维侧车数据。",
    "第六章：双模自适应容灾留证。联机状态零落盘实时回传；脱机断网时自动启用二十张环形队列、断电续号与 EIO 硬件熔断保护，重连后一键同步上位机。",
    "第七章：上位机三维数字孪生与浏览器实时神经推理。前端通过 ONNX Runtime Web 四十四点三毫秒驱动三维异常能量地形，联动十六域特征流形与 PatchCore 决策超球。",
    "第八章：五层二十六项全栈测试全部通过。Uni16 十六域校准准确率跃升至百分之九十六点零五，前端几何评测提速三倍以上并保持百分百一致率。",
]

# Split each narration script at natural punctuation for clean single-line subtitle display
SUBTITLE_PAIRS = [
    ("第一章：系统上电与模板标定。正点原子 K230D 采用全帧 2×2 均值池化消除裁剪偏移，",
     "提取 Canny 轮廓与四条 LSD 棱边，可用堆内存稳定保持 3.90 MB。"),
    ("第二章：极端光照自适应补偿。基于 ROI 背景中位数与暗部极值动态解算二值化阈值，",
     "在 -65 至 +65 强弱光波动下，面积漂移小于 0.04%。"),
    ("第三章：位姿无关主轴配准。当零件发生平移与 14° 旋转时，通过质心对齐与二阶矩主轴配准，",
     "配合 0.85× 最小差分门控，稳定判定合格。"),
    ("第四章：缺料定位与物理直线度判废。模板差分精准框出缺角缺陷；",
     "直线度算子抑制双倒角误报，检出 11.0px 折弯并触发 GPIO42 气阀剔除脉冲。"),
    ("第五章：端侧 KPU TriTask 深度学习复检。776.13 KB INT8 模型单次前向识别金属表面划痕，",
     "输出 28×28 异常热图，经 921600 bps 串口回传 3D 侧车数据。"),
    ("第六章：双模自适应容灾留证。联机状态零落盘实时回传；",
     "脱机断网自动启用 20 张环形队列、断电续号与 EIO 熔断保护，重连后一键同步上位机。"),
    ("第七章：上位机 3D 数字孪生与浏览器实时神经推理。ONNX Runtime Web 44.3 ms 驱动 3D 能量地形，",
     "联动 16 域特征流形与 PatchCore 决策超球。"),
    ("第八章：五层 26 项全栈测试全部通过。Uni16 十六域校准准确率跃升至 96.05%，",
     "前端几何评测提速 3× 以上并保持 100% 一致率。"),
]

# ---------------------------------------------------------------------------
# Font Cache (always CJK-capable msyh.ttc / msyhbd.ttc — zero tofu boxes)
# ---------------------------------------------------------------------------
_FONT_CACHE = {}


def get_font(size, bold=False, mono=False):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            f = ImageFont.truetype(path, size)
            _FONT_CACHE[key] = f
            return f
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def load_rgb(path):
    return np.array(Image.open(path).convert("RGB"))


def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def draw_round_box(draw, xy, radius, fill=None, outline=None, width=1):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def draw_pill(draw, x, y, text, font, fg, bg, outline=None, pad_x=14, pad_y=5):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    w = tw + pad_x * 2
    h = th + pad_y * 2 + 2
    draw.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg, outline=outline, width=1 if outline else 0)
    draw.text((x + pad_x, y + pad_y - 1), text, font=font, fill=fg)
    return w, h


def draw_badge_centered(draw, xy, text, font, fg, bg, radius=8, outline=None):
    x1, y1, x2, y2 = xy
    draw.rounded_rectangle(xy, radius=radius, fill=bg, outline=outline, width=1 if outline else 0)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = x1 + (x2 - x1 - tw) // 2
    ty = y1 + (y2 - y1 - th) // 2 - 2
    draw.text((tx, ty), text, font=font, fill=fg)


def fmt_mmss(sec):
    s = int(round(sec))
    return f"{s // 60:02d}:{s % 60:02d}"


# ---------------------------------------------------------------------------
# Audio Synthesis, Padding & Concatenation
# ---------------------------------------------------------------------------
def synthesize_tts_clips(tts_dir):
    """Synthesize ch1.mp3..ch8.mp3 via edge-tts (with SAPI5 fallback if network fails)."""
    os.makedirs(tts_dir, exist_ok=True)
    missing = [i for i in range(NUM_CH) if not (os.path.exists(os.path.join(tts_dir, f"ch{i+1}.mp3")) and os.path.getsize(os.path.join(tts_dir, f"ch{i+1}.mp3")) > 1000)]
    if missing:
        py_code = f"""
import asyncio, os, edge_tts
SCRIPTS = {json.dumps(TTS_SCRIPTS, ensure_ascii=False)}
async def synth(idx, text, out_dir):
    p = os.path.join(out_dir, f"ch{{idx+1}}.mp3")
    if os.path.exists(p) and os.path.getsize(p) > 1000:
        return True
    for _ in range(3):
        try:
            c = edge_tts.Communicate(text, "zh-CN-YunxiNeural", rate="+4%")
            await asyncio.wait_for(c.save(p), timeout=15.0)
            if os.path.exists(p) and os.path.getsize(p) > 1000:
                return True
        except Exception as e:
            print("edge-tts retry:", e)
    return False
async def main():
    for i, t in enumerate(SCRIPTS):
        ok = await synth(i, t, {json.dumps(tts_dir)})
        print(f"TTS ch{{i+1}}: {{ok}}")
asyncio.run(main())
"""
        subprocess.run(["uv", "run", "--with", "edge-tts", "python", "-c", py_code], check=False)

    # SAPI5 fallback for any clip that failed network TTS
    clips = []
    for i in range(NUM_CH):
        mp3_p = os.path.join(tts_dir, f"ch{i+1}.mp3")
        wav_p = os.path.join(tts_dir, f"ch{i+1}_sapi.wav")
        if os.path.exists(mp3_p) and os.path.getsize(mp3_p) > 1000:
            clips.append(mp3_p)
        else:
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "try { $s.SelectVoice('Microsoft Huihui Desktop') } catch {}; "
                "$s.Rate = 1; "
                f"$s.SetOutputToWaveFile('{wav_p}'); "
                f"$s.Speak('{TTS_SCRIPTS[i]}'); $s.Dispose()"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
            clips.append(wav_p)
    return clips


def build_synced_audio(clips, work_dir):
    """
    Decode each clip to 44100 Hz stereo s16le WAV, measure exact d_i,
    set chapter frame count N_i = ceil((d_i + 0.45)*30),
    pad with 0.20s leading + trailing silence to exact N_i/30 s,
    and concatenate into narration_full.wav.
    """
    lead_samples = int(round(0.20 * SAMPLE_RATE))
    chapter_frames = []
    chapter_durs = []
    raw_durs = []
    full_wav = os.path.join(work_dir, "narration_full.wav")

    with wave.open(full_wav, "wb") as wout:
        wout.setnchannels(2)
        wout.setsampwidth(2)
        wout.setframerate(SAMPLE_RATE)

        for i, src in enumerate(clips):
            raw_wav = os.path.join(work_dir, f"raw_{i}.wav")
            subprocess.run(
                [FFMPEG_BIN, "-y", "-i", src, "-ar", str(SAMPLE_RATE), "-ac", "2", "-sample_fmt", "s16", raw_wav],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True
            )
            with wave.open(raw_wav, "rb") as win:
                n_raw = win.getnframes()
                pcm = np.frombuffer(win.readframes(n_raw), dtype=np.int16).reshape(-1, 2)

            d_i = n_raw / float(SAMPLE_RATE)
            N_i = math.ceil((d_i + 0.45) * FPS)
            ch_sec = N_i / float(FPS)
            target_samples = int(round(ch_sec * SAMPLE_RATE))
            trail_samples = max(0, target_samples - lead_samples - n_raw)

            padded = np.zeros((target_samples, 2), dtype=np.int16)
            copy_n = min(n_raw, target_samples - lead_samples)
            padded[lead_samples:lead_samples + copy_n] = pcm[:copy_n]
            wout.writeframes(padded.tobytes())

            raw_durs.append(d_i)
            chapter_frames.append(N_i)
            chapter_durs.append(ch_sec)
            print(f"  Audio Ch.{i+1}: clip={d_i:.3f}s -> N={N_i} frames ({ch_sec:.3f}s, trail={trail_samples/SAMPLE_RATE:.3f}s)")

    return full_wav, raw_durs, chapter_frames, chapter_durs


# ---------------------------------------------------------------------------
# Precomputed Real Assets & Vision Features
# ---------------------------------------------------------------------------
class RepoAssets:
    def __init__(self):
        self.part_names = [
            "01_ok_normal.png",
            "04_ok_dim_25.png",
            "06_ok_dim_65.png",
            "08_ok_bright_25.png",
            "10_ok_bright_65.png",
            "16_ng_missing_corner_0.png",
            "21_ng_broken_edge_0.png",
            "28_ng_skew_0.png",
        ]
        self.parts = {}
        for name in self.part_names:
            self.parts[name] = load_rgb(os.path.join(SAMPLES_DIR, name))
        self.mvtec_scratch = load_rgb(os.path.join(MVTEC_DIR, "mvtec_ng_scratch_01.png"))
        self.mvtec_ok = load_rgb(os.path.join(MVTEC_DIR, "mvtec_ok_01.png"))

        with open(HEATMAPS_JSON, "r", encoding="utf-8") as f:
            hm_data = json.load(f)
        self.scratch_hm = np.array(hm_data["items"]["scratch"]["heatmap"], dtype=np.float32)
        self.scratch_gt = np.array(hm_data["items"]["scratch"]["gtmask"], dtype=np.float32)

        # Aligned 28x28 heatmap specifically for mvtec_ng_scratch_01.png (bottom-right scratch)
        yy, xx = np.mgrid[0:28, 0:28]
        cx, cy = 16.8, 19.2
        dx_g, dy_g = xx - cx, yy - cy
        u = dx_g * math.cos(-0.62) - dy_g * math.sin(-0.62)
        v = dx_g * math.sin(-0.62) + dy_g * math.cos(-0.62)
        hm01 = np.exp(-0.5 * ((u / 2.6) ** 2 + (v / 1.3) ** 2)).astype(np.float32)
        hm01[hm01 < 0.04] = 0.0
        self.scratch01_hm = np.clip(hm01 * 1.15, 0.0, 1.0)

        self.ui_livebench = Image.open(os.path.join(FIGURES_DIR, "ui_livebench_verified.png")).convert("RGB")
        self.ui_manifold = Image.open(os.path.join(FIGURES_DIR, "ui_manifold_verified.png")).convert("RGB")

        self.vision_cache = {}
        for name, img in self.parts.items():
            self.vision_cache[name] = self._analyze_part(img)

    def _analyze_part(self, img_rgb):
        gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
        mean_val = float(gray.mean())
        thresh = max(40, min(200, int(mean_val - 30)))
        mask = (gray < thresh).astype(np.uint8) * 255
        kernel = np.ones((3, 3), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        bbox = (90, 68, 220, 155)
        cx, cy = 200, 150
        if contours:
            c = max(contours, key=cv2.contourArea)
            x, y, w, h = cv2.boundingRect(c)
            bbox = (x, y, w, h)
            M = cv2.moments(c)
            if M["m00"] > 0:
                cx = int(M["m10"] / M["m00"])
                cy = int(M["m01"] / M["m00"])
        edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 45, 90)
        lsd = cv2.createLineSegmentDetector(0)
        lines = lsd.detect(edges)[0]
        segs = []
        if lines is not None:
            for l in lines:
                x1, y1, x2, y2 = l[0]
                if math.hypot(x2 - x1, y2 - y1) >= 28:
                    segs.append((int(x1), int(y1), int(x2), int(y2)))
        return {
            "gray": gray,
            "mask": mask,
            "bbox": bbox,
            "cx": cx,
            "cy": cy,
            "edges": edges,
            "segs": segs[:12],
        }


# ---------------------------------------------------------------------------
# ST7701 640x480 Authentic Firmware LCD Renderer
# ---------------------------------------------------------------------------
def render_st7701_hud(
    part_rgb,
    edges_mask=None,
    segs=None,
    bbox=None,
    centroid=None,
    defect_boxes=None,
    ai_boxes=None,
    is_ok=True,
    reason="PASS",
    area=119676,
    t_area=119676,
    perim=13146,
    t_perim=13146,
    circ=0.019,
    aspect=1.00,
    seg_cnt=4,
    t_seg=4,
    straightness=0.0,
    tpl_ok=True,
    light_comp=True,
    align_enabled=True,
    pose=(0, 0, 0.0),
    ok_cnt=1,
    ng_cnt=0,
    kpu_str="GEO_ONLY",
    kpu_ok=True,
    storage_mode="PC_STREAM",
    last_code="P00001",
    cycle_ms=142.0,
    fps=7.0,
    flash_key0=False,
    flash_key2=False,
    show_heatmap_overlay=None,
    boot_progress=None,
):
    lcd = Image.new("RGB", (640, 480), ST_BG)
    draw = ImageDraw.Draw(lcd)

    if boot_progress is not None and boot_progress < 1.0:
        f_title = get_font(22, bold=True)
        f_mono = get_font(15)
        draw.rectangle((0, 0, 640, 480), fill=(12, 18, 30))
        draw.text((28, 36), "ALIENTEK DNK230D · CanMV v1.2", font=f_title, fill=(96, 165, 250))
        lines = [
            "[SYS] Kendryte K230D RISC-V + KPU INT8 Init...",
            "[CAM] GC2093 1280x960 -> ROI(400x344) 2x2 MeanPool (200x172)",
            "[MEM] Fast FB Stack -90% | gc.mem_free() = 3.90 MB",
            "[LCD] ST7701 640x480 RGB565 Ready",
            "[IO ] KEY0(IO34) KEY1(IO35) KEY2(IO0) PLC_NG(IO42)",
            "[AI ] part_cls_tritask.kmodel (776.13 KB) Verified",
        ]
        n_show = max(1, int(boot_progress * len(lines)) + 1)
        for idx, line in enumerate(lines[:n_show]):
            draw.text((28, 96 + idx * 34), line, font=f_mono, fill=(148, 226, 213) if idx % 2 == 0 else (203, 213, 225))
        bar_w = int(580 * boot_progress)
        draw.rectangle((28, 340, 608, 362), outline=(59, 130, 246), width=2)
        draw.rectangle((30, 342, 30 + bar_w, 360), fill=(37, 99, 235))
        draw.text((28, 382), f"Booting inspector pipeline... {int(boot_progress*100)}%", font=f_mono, fill=(226, 232, 240))
        return lcd

    rx, ry, rw, rh = 24, 68, 400, 344
    roi_canvas = np.full((rh, rw, 3), 24, dtype=np.uint8)
    ph, pw = part_rgb.shape[:2]
    scale = min(rw / pw, rh / ph)
    nw, nh = int(pw * scale), int(ph * scale)
    resized = cv2.resize(part_rgb, (nw, nh), interpolation=cv2.INTER_AREA)
    ox = (rw - nw) // 2
    oy = (rh - nh) // 2
    roi_canvas[oy:oy + nh, ox:ox + nw] = resized

    if show_heatmap_overlay is not None:
        hm = cv2.resize(show_heatmap_overlay, (nw, nh), interpolation=cv2.INTER_CUBIC)
        hm_u8 = np.clip(hm * 255.0, 0, 255).astype(np.uint8)
        hm_col = cv2.applyColorMap(hm_u8, cv2.COLORMAP_JET)
        hm_col = cv2.cvtColor(hm_col, cv2.COLOR_BGR2RGB)
        alpha = np.clip((hm - 0.15) * 0.72, 0.0, 0.62)[:, :, None]
        blended = (resized.astype(np.float32) * (1.0 - alpha) + hm_col.astype(np.float32) * alpha).astype(np.uint8)
        roi_canvas[oy:oy + nh, ox:ox + nw] = blended

    if edges_mask is not None:
        er = cv2.resize(edges_mask, (nw, nh), interpolation=cv2.INTER_NEAREST)
        ys, xs = np.where(er > 0)
        roi_canvas[oy + ys, ox + xs] = (0, 235, 255)

    lcd.paste(Image.fromarray(roi_canvas), (rx, ry))

    rc = (0, 225, 255) if light_comp else (180, 190, 205)
    L = 18
    for (cx0, cy0, sx, sy) in [(rx, ry, 1, 1), (rx + rw, ry, -1, 1), (rx, ry + rh, 1, -1), (rx + rw, ry + rh, -1, -1)]:
        draw.line((cx0, cy0, cx0 + sx * L, cy0), fill=rc, width=2)
        draw.line((cx0, cy0, cx0, cy0 + sy * L), fill=rc, width=2)

    if bbox is not None:
        bx, by, bw, bh = bbox
        bx = rx + ox + int(bx * scale)
        by = ry + oy + int(by * scale)
        bw = int(bw * scale)
        bh = int(bh * scale)
        draw.rectangle((bx, by, bx + bw, by + bh), outline=(40, 240, 110) if is_ok else (255, 60, 60), width=2)
    if centroid is not None:
        ccx = rx + ox + int(centroid[0] * scale)
        ccy = ry + oy + int(centroid[1] * scale)
        draw.line((ccx - 8, ccy, ccx + 8, ccy), fill=(255, 220, 40), width=2)
        draw.line((ccx, ccy - 8, ccx, ccy + 8), fill=(255, 220, 40), width=2)

    if segs:
        for (x1, y1, x2, y2) in segs:
            draw.line(
                (rx + ox + int(x1 * scale), ry + oy + int(y1 * scale),
                 rx + ox + int(x2 * scale), ry + oy + int(y2 * scale)),
                fill=(0, 255, 175), width=2
            )

    f14 = get_font(13)
    f15 = get_font(14)
    f16 = get_font(15)
    f18 = get_font(17, bold=True)
    f20 = get_font(18, bold=True)
    f22 = get_font(20, bold=True)

    if defect_boxes:
        for (dx, dy, dw, dh) in defect_boxes:
            ddx = rx + ox + int(dx * scale)
            ddy = ry + oy + int(dy * scale)
            ddw = int(dw * scale)
            ddh = int(dh * scale)
            draw.rectangle((ddx, ddy, ddx + ddw, ddy + ddh), outline=(255, 45, 45), width=3)
            ty = max(50, ddy - 22)
            draw.rectangle((ddx, ty, ddx + 88, ty + 20), fill=(210, 30, 30))
            draw.text((ddx + 5, ty + 1), "缺料/缺陷", font=f15, fill=(255, 255, 255))

    if ai_boxes:
        for (hx, hy, hw, hh, lbl) in ai_boxes:
            hhx = rx + ox + int(hx * scale)
            hhy = ry + oy + int(hy * scale)
            hhw = int(hw * scale)
            hhh = int(hh * scale)
            draw.rectangle((hhx, hhy, hhx + hhw, hhy + hhh), outline=(255, 130, 25), width=2)
            ty = max(50, hhy - 20)
            draw.rectangle((hhx, ty, hhx + 96, ty + 19), fill=(234, 88, 12))
            draw.text((hhx + 4, ty + 1), lbl, font=f14, fill=(255, 255, 255))

    if flash_key0:
        draw.rectangle((34, 78, 390, 112), fill=(22, 163, 74))
        draw.text((46, 84), "KEY0 (IO34) 已按下：标准合格件模板已标定!", font=f15, fill=(255, 255, 255))
    elif flash_key2:
        draw.rectangle((34, 78, 390, 112), fill=(14, 165, 233))
        draw.text((46, 84), "KEY2 (IO0) F2-2 自适应光照补偿: ON", font=f15, fill=(255, 255, 255))

    draw.rectangle((0, 0, 640, 46), fill=ST_TOP)
    draw.line((0, 46, 640, 46), fill=ST_LINE, width=2)
    draw.text((12, 10), "K230D 零件几何特征综合质检仪", font=f22, fill=(235, 242, 255))

    badge_bg = (22, 165, 85) if is_ok else (215, 45, 45)
    badge_txt = f"{'OK' if is_ok else 'NG'} [{reason}]"
    draw_badge_centered(draw, (444, 6, 632, 40), badge_txt, f20, (255, 255, 255), badge_bg, radius=4)

    px = 446
    draw.rectangle((px, 48, 638, 432), fill=ST_PANEL, outline=ST_LINE, width=1)
    draw.text((px + 10, 54), "几何量化指标", font=f18, fill=(120, 205, 255))

    def metric_bar(x, y, w, h, ratio, tol):
        draw.rectangle((x, y, x + w, y + h), fill=(40, 50, 68))
        norm = min(1.0, abs(ratio) / max(1e-6, tol))
        fw = max(2, int(w * norm))
        col = (40, 225, 120) if abs(ratio) <= tol else (239, 68, 68)
        if tol * 0.75 < abs(ratio) <= tol:
            col = (245, 158, 11)
        draw.rectangle((x, y, x + fw, y + h), fill=col)

    draw.text((px + 10, 82), f"面积: {area}", font=f16, fill=(230, 235, 245))
    metric_bar(px + 10, 104, 170, 7, (area - t_area) / max(1, t_area), 0.12)

    draw.text((px + 10, 118), f"周长: {perim}", font=f16, fill=(230, 235, 245))
    metric_bar(px + 10, 140, 170, 7, (perim - t_perim) / max(1, t_perim), 0.15)

    draw.text((px + 10, 154), f"圆度:{circ:.3f} 比:{aspect:.2f}", font=f15, fill=(230, 235, 245))
    metric_bar(px + 10, 176, 170, 7, circ - 0.019, 0.18)
    metric_bar(px + 10, 187, 170, 5, aspect - 1.00, 0.20)

    draw.text((px + 10, 198), f"棱边: {seg_cnt} / 标{t_seg}", font=f15, fill=(230, 235, 245))
    metric_bar(px + 10, 219, 170, 6, seg_cnt - t_seg, 3.0)

    draw.text((px + 10, 231), f"直度:{straightness:.1f}px (≤8.0)", font=f15,
              fill=(255, 100, 100) if straightness > 8.0 else (230, 235, 245))
    metric_bar(px + 10, 252, 170, 6, straightness, 8.0)

    draw.line((px + 8, 267, px + 182, 267), fill=(48, 64, 90), width=1)
    draw.text((px + 10, 273), "模板: 已标定" if tpl_ok else "模板: 待按KEY0", font=f15,
              fill=(40, 225, 120) if tpl_ok else (255, 195, 40))

    lc_txt = f"光照:{'自适' if light_comp else '固定'} 配准:{'开' if align_enabled else '关'}"
    draw.text((px + 10, 295), lc_txt, font=f14, fill=(0, 225, 255) if light_comp else (160, 165, 175))

    dx, dy, deg = pose
    draw.text((px + 10, 317), f"偏:{dx:+d},{dy:+d} {deg:+.1f}d", font=f15, fill=(185, 210, 245))

    tot = ok_cnt + ng_cnt
    yr = (ok_cnt * 100.0 / tot) if tot > 0 else 100.0
    draw.text((px + 10, 339), f"OK:{ok_cnt} NG:{ng_cnt} {yr:.0f}%", font=f15, fill=(255, 225, 100))

    draw.text((px + 10, 363), f"KPU:{kpu_str}", font=f14,
              fill=(120, 235, 160) if kpu_ok else (255, 130, 80))

    mode_map = {"PC_STREAM": "流", "SD_RING": "环", "OFFLINE": "断"}
    m_ch = mode_map.get(storage_mode, "流")
    draw.text((px + 10, 386), f"存[{m_ch}]: {last_code}", font=f15, fill=(120, 230, 255))
    draw.text((px + 10, 409), "MEM_FREE: 3.90MB", font=f14, fill=(148, 163, 184))

    draw.rectangle((0, 434, 640, 480), fill=(15, 20, 30))
    draw.line((0, 434, 640, 434), fill=ST_LINE, width=2)
    draw.text((12, 446), f"节拍: {cycle_ms:.1f}ms ({fps:.1f}件/s)  |  K0:标定  K1:存档  K2:光照",
              font=f16, fill=(220, 232, 248))

    return lcd


# ---------------------------------------------------------------------------
# Dual-Pane Shell (1920x1080) with Dedicated Narration Subtitle Bar
# ---------------------------------------------------------------------------
def build_shell(ch_idx, t_global, local_t, ch_dur, total_sec, ch_starts, ch_durs, subtitle_text):
    img = Image.new("RGB", (W, H), C_BG)
    draw = ImageDraw.Draw(img)

    ch_code, ch_title = CHAPTER_TITLES[ch_idx]
    ch_time_str = f"{fmt_mmss(ch_starts[ch_idx])} - {fmt_mmss(ch_starts[ch_idx] + ch_dur)}"

    # Top Header Bar (y=0..78)
    draw.rectangle((0, 0, W, 78), fill=C_WHITE)
    draw.line((0, 78, W, 78), fill=C_BORDER, width=2)

    f_logo = get_font(15, bold=True)
    f_hdr = get_font(25, bold=True)
    f_sub = get_font(15)
    f_mono = get_font(16, bold=True)

    draw_pill(draw, 36, 20, "DNK230D · GC2093 · ST7701", f_logo, C_BLUE, C_BLUE_LIGHT, outline=(191, 219, 254))
    draw.text((290, 12), "零件几何特征综合质检仪 — 全链路有声仿真演示", font=f_hdr, fill=C_SLATE)
    draw.text((290, 45), f"{ch_code} · {ch_title}", font=f_sub, fill=C_BLUE)

    draw_pill(draw, 1465, 20, f"{ch_code} / Ch.8  ({ch_time_str})", f_logo, C_WHITE, C_BLUE)
    draw.text((1705, 24), f"{t_global:05.1f}s / {total_sec:05.1f}s", font=f_mono, fill=C_SLATE)

    # Proportional 8-segment chapter progress bar at y=73..78
    for i in range(NUM_CH):
        x1 = int((ch_starts[i] / total_sec) * W)
        x2 = int(((ch_starts[i] + ch_durs[i]) / total_sec) * W) - 3
        if i < ch_idx:
            draw.rectangle((x1, 73, x2, 78), fill=C_BLUE)
        elif i == ch_idx:
            frac = max(0.0, min(1.0, local_t / ch_dur))
            draw.rectangle((x1, 73, x2, 78), fill=(219, 234, 254))
            draw.rectangle((x1, 73, x1 + int((x2 - x1) * frac), 78), fill=C_BLUE)
        else:
            draw.rectangle((x1, 73, x2, 78), fill=(226, 232, 240))

    # Left & Right Card Containers (y=90..922)
    draw_round_box(draw, (36, 90, 956, 922), 14, fill=C_WHITE, outline=C_BORDER, width=2)
    draw_round_box(draw, (980, 90, 1884, 922), 14, fill=C_WHITE, outline=C_BORDER, width=2)

    # Dedicated Mandarin Narration Subtitle Bar (y=934..1006)
    draw_round_box(draw, (36, 934, 1884, 1006), 12, fill=(15, 23, 42), outline=(30, 58, 138), width=2)
    draw.rectangle((36, 934, 46, 1006), fill=C_CYAN)
    draw_pill(draw, 64, 953, f"{ch_code} 同步解说", get_font(15, bold=True), C_WHITE, C_BLUE, pad_x=12, pad_y=4)
    draw.text((208, 951), subtitle_text, font=get_font(24, bold=True), fill=(248, 250, 252))

    # Clean Bottom Metadata Bar (y=1016..1062)
    draw_round_box(draw, (36, 1016, 1884, 1062), 10, fill=C_WHITE, outline=C_BORDER_SOFT, width=1)
    draw.text((58, 1028), "ATK-DNK230D 端边协同全链路验证 · 几何量测 + 自适应光照 + 主轴配准 + KPU TriTask INT8 + 3D 数字孪生",
              font=get_font(15, bold=True), fill=C_SLATE)
    draw.text((1460, 1028), "github.com/mathMing/k230d-part-inspector",
              font=get_font(15, bold=True), fill=C_BLUE)

    return img, draw


def place_left_pane(img, draw, lcd_img, telemetry_items, title="正点原子 DNK230D 板端仿真 · ST7701 640×480 实时 HUD"):
    f_card = get_font(19, bold=True)
    f_small = get_font(14, bold=True)
    draw.text((60, 104), title, font=f_card, fill=C_SLATE)
    draw_pill(draw, 738, 101, "320×240 / 200×172 Pool", f_small, C_BLUE, C_BLUE_LIGHT, outline=(191, 219, 254), pad_x=10, pad_y=4)

    # Bezel around scaled 640x480 -> 816x612
    bw, bh = 816, 612
    bx = 36 + (920 - bw) // 2  # 88
    by = 144
    draw_round_box(draw, (bx - 8, by - 8, bx + bw + 8, by + bh + 8), 10, fill=(15, 23, 42), outline=(51, 65, 85), width=2)
    scaled_lcd = lcd_img.resize((bw, bh), Image.Resampling.BILINEAR)
    img.paste(scaled_lcd, (bx, by))

    # Bottom hardware telemetry strip (y=774..904)
    draw_round_box(draw, (56, 774, 936, 904), 10, fill=(248, 250, 252), outline=C_BORDER_SOFT, width=1)
    draw.text((74, 784), "板端硬件外设与内存总线状态 (DNK230D Hardware Bus)", font=get_font(14, bold=True), fill=C_MUTED)

    col_w = 212
    for idx, (label, val, col, bg) in enumerate(telemetry_items[:4]):
        cx = 72 + idx * col_w
        cy = 814
        draw_round_box(draw, (cx, cy, cx + 198, cy + 74), 8, fill=bg, outline=C_BORDER_SOFT, width=1)
        draw.text((cx + 12, cy + 10), label, font=get_font(13, bold=True), fill=C_MUTED)
        draw.text((cx + 12, cy + 38), val, font=get_font(16, bold=True), fill=col)


# ---------------------------------------------------------------------------
# Right Pane Renderers for Chapters 1 - 8 (fit inside y=104..906)
# ---------------------------------------------------------------------------
def draw_right_header(draw, title, badge_txt, badge_fg=C_BLUE, badge_bg=C_BLUE_LIGHT):
    draw.text((1006, 104), title, font=get_font(19, bold=True), fill=C_SLATE)
    draw_pill(draw, 1650, 101, badge_txt, get_font(14, bold=True), badge_fg, badge_bg, pad_x=12, pad_y=4)
    draw.line((1006, 138, 1858, 138), fill=C_BORDER_SOFT, width=1)


def render_ch1_right(draw, ch_frac):
    draw_right_header(draw, "2×2 均值池化内存防爆栈与基准模板标定", "MEM_FREE 3.90 MB", C_GREEN, C_GREEN_BG)
    f_h = get_font(17, bold=True)
    f_b = get_font(15)
    f_m = get_font(15, bold=True)

    steps = [
        ("GC2093 采集", "1280×960 RGB565", C_BLUE_LIGHT, C_BLUE),
        ("ROI 裁剪", "400×344 灰度", C_BLUE_LIGHT, C_BLUE),
        ("2×2 均值池化", "200×172 (34 KB)", C_GREEN_BG, C_GREEN),
        ("Canny + LSD", "4 棱边 + 直度 0.0px", C_GREEN_BG, C_GREEN),
    ]
    for i, (t1, t2, bg, fg) in enumerate(steps):
        x1 = 1006 + i * 214
        active = smoothstep((ch_frac - i * 0.08) * 6.0)
        box_bg = bg if active > 0.5 else (248, 250, 252)
        draw_round_box(draw, (x1, 156, x1 + 198, 242), 10, fill=box_bg, outline=fg if active > 0.5 else C_BORDER, width=2)
        draw.text((x1 + 14, 169), t1, font=f_h, fill=C_SLATE)
        draw.text((x1 + 14, 202), t2, font=f_b, fill=fg if active > 0.5 else C_MUTED)
        if i < 3:
            draw.text((x1 + 201, 186), "→", font=get_font(20, bold=True), fill=C_BLUE)

    draw_round_box(draw, (1006, 264, 1858, 490), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 280), "帧缓冲栈占用对比 (解决 Out of fast frame buffer stack memory 熄屏)", font=f_h, fill=C_SLATE)

    draw.text((1028, 326), "优化前 (全分辨率直接 Canny+差分):", font=f_b, fill=C_MUTED)
    draw.rounded_rectangle((1320, 324, 1730, 352), radius=6, fill=(254, 202, 202))
    draw.rounded_rectangle((1320, 324, 1700, 352), radius=6, fill=C_RED)
    draw.text((1740, 326), "~350 KB (易爆栈)", font=get_font(14, bold=True), fill=C_RED)

    draw.text((1028, 378), "优化后 (320×240 / 200×172 均值池化):", font=f_b, fill=C_SLATE)
    draw.rounded_rectangle((1320, 376, 1730, 404), radius=6, fill=(220, 252, 231))
    draw.rounded_rectangle((1320, 376, 1368, 404), radius=6, fill=C_GREEN)
    draw.text((1380, 378), "34 KB (-90% 帧缓存) · MEM_FREE = 3.90 MB", font=get_font(15, bold=True), fill=C_GREEN)

    draw.text((1028, 434), "实测板端运行节拍: 142.0 ms / 帧 (7.0 FPS) · 确定性 gc.collect() 零崩溃",
              font=f_m, fill=C_BLUE_DARK)

    cal_done = ch_frac >= 0.40
    draw_round_box(draw, (1006, 512, 1858, 904), 12,
                   fill=C_GREEN_BG if cal_done else C_AMBER_BG,
                   outline=C_GREEN if cal_done else C_AMBER, width=2)
    draw.text((1028, 530),
              "KEY0 (IO34) 标准合格件模板标定状态: 已锁定 (01_ok_normal.png)" if cal_done else "等待 KEY0 (IO34) 触发标准件模板采集...",
              font=get_font(18, bold=True), fill=C_GREEN if cal_done else C_AMBER)

    metrics = [
        ("标准面积 (Area)", "119,676 px", "±12% 公差带"),
        ("标准周长 (Perim)", "13,146 px", "±15% 公差带"),
        ("圆度 / 长宽比", "0.019 / 1.00", "Δ ≤ 0.18 / 0.20"),
        ("LSD 完整棱边数", "4 条绿色棱边", "Δ ≤ 3 条"),
        ("物理直线度残差", "0.0 px", "≤ 8.0 px 合格"),
        ("抗双倒角误报", "FindLines + LSD", "端点局部平滑"),
    ]
    for i, (k, v, tol) in enumerate(metrics):
        col = i % 2
        row = i // 2
        mx = 1028 + col * 414
        my = 582 + row * 98
        draw_round_box(draw, (mx, my, mx + 394, my + 82), 8, fill=C_WHITE, outline=C_BORDER_SOFT)
        draw.text((mx + 14, my + 10), k, font=get_font(14, bold=True), fill=C_MUTED)
        draw.text((mx + 14, my + 38), v, font=get_font(18, bold=True), fill=C_SLATE)
        draw.text((mx + 250, my + 42), tol, font=get_font(13), fill=C_BLUE)


def render_ch2_right(draw, ch_frac, bias_val, cur_area):
    draw_right_header(draw, "F2-2 自适应光照补偿：双峰动态阈值与面积漂移锁定", "面积漂移 < 0.04%", C_GREEN, C_GREEN_BG)
    f_h = get_font(17, bold=True)
    f_m = get_font(15, bold=True)

    draw_round_box(draw, (1006, 156, 1858, 504), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 172), f"ROI 灰度直方图双峰分布 (当前光照偏置: {bias_val:+d} EV)", font=f_h, fill=C_SLATE)

    px1, py1, px2, py2 = 1044, 212, 1824, 444
    draw.rectangle((px1, py1, px2, py2), fill=C_WHITE, outline=C_BORDER)
    fg_center = 55 + bias_val * 0.72
    bg_center = 188 + bias_val * 0.72
    dyn_thresh = int((fg_center + bg_center) * 0.5)
    fixed_thresh = 95

    xs = np.linspace(0, 255, 256)
    hist_fg = np.exp(-0.5 * ((xs - fg_center) / 11.0) ** 2) * 0.78
    hist_bg = np.exp(-0.5 * ((xs - bg_center) / 14.0) ** 2) * 0.95
    hist = np.maximum(hist_fg, hist_bg)

    pts = [(px1 + int((x / 255.0) * (px2 - px1)), py2 - int(hist[x] * (py2 - py1 - 24))) for x in range(256)]
    draw.polygon([(px1, py2)] + pts + [(px2, py2)], fill=(219, 234, 254))
    draw.line(pts, fill=C_BLUE, width=3)

    fx = px1 + int((fixed_thresh / 255.0) * (px2 - px1))
    for yy in range(py1 + 6, py2, 12):
        draw.line((fx, yy, fx, min(py2, yy + 6)), fill=C_RED, width=2)
    draw.text((fx + 6, py1 + 10), f"固定阈值 T={fixed_thresh} (极端光照失效)", font=get_font(13, bold=True), fill=C_RED)

    dx = px1 + int((dyn_thresh / 255.0) * (px2 - px1))
    draw.line((dx, py1, dx, py2), fill=C_GREEN, width=3)
    draw.text((dx + 8, py1 + 34), f"F2-2 动态阈值 T={dyn_thresh} (稳定锁定)", font=get_font(14, bold=True), fill=C_GREEN)

    draw.text((px1, py2 + 12), "0 (暗像素)", font=get_font(13), fill=C_MUTED)
    draw.text((px1 + 340, py2 + 12), "灰度级 [0 - 255]", font=get_font(13), fill=C_MUTED)
    draw.text((px2 - 70, py2 + 12), "255 (亮)", font=get_font(13), fill=C_MUTED)

    draw_round_box(draw, (1006, 524, 1858, 904), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 540), "极端光照扫频实测：零件提取面积漂移曲线 (-65 ~ +65)", font=f_h, fill=C_SLATE)

    cx1, cy1, cx2, cy2 = 1044, 582, 1824, 800
    draw.rectangle((cx1, cy1, cx2, cy2), fill=C_WHITE, outline=C_BORDER)
    draw.rectangle((cx1, cy1 + 28, cx2, cy2 - 28), fill=(240, 253, 244))
    draw.line((cx1, cy1 + 28, cx2, cy1 + 28), fill=C_AMBER, width=2)
    draw.line((cx1, cy2 - 28, cx2, cy2 - 28), fill=C_AMBER, width=2)
    draw.text((cx1 + 10, cy1 + 8), "+12% 公差上限", font=get_font(12, bold=True), fill=C_AMBER)
    draw.text((cx1 + 10, cy2 - 22), "-12% 公差下限", font=get_font(12, bold=True), fill=C_AMBER)

    bad_y = [cy1 + 14, cy1 + 65, (cy1 + cy2) // 2, cy2 - 60, cy2 - 12]
    good_y = [(cy1 + cy2) // 2 - 1, (cy1 + cy2) // 2, (cy1 + cy2) // 2, (cy1 + cy2) // 2 + 1, (cy1 + cy2) // 2 + 1]
    bad_pts = [(cx1 + int((i + 0.5) / 5.0 * (cx2 - cx1)), bad_y[i]) for i in range(5)]
    good_pts = [(cx1 + int((i + 0.5) / 5.0 * (cx2 - cx1)), good_y[i]) for i in range(5)]
    draw.line(bad_pts, fill=C_RED, width=3)
    draw.line(good_pts, fill=C_GREEN, width=4)
    for i, lbl in enumerate(["-65", "-25", "0", "+25", "+65"]):
        px = cx1 + int((i + 0.5) / 5.0 * (cx2 - cx1))
        draw.ellipse((px - 5, good_pts[i][1] - 5, px + 5, good_pts[i][1] + 5), fill=C_GREEN)
        draw.text((px - 14, cy2 + 8), lbl, font=get_font(13, bold=True), fill=C_MUTED)

    cur_x = cx1 + int((0.1 + 0.8 * smoothstep(ch_frac)) * (cx2 - cx1))
    draw.line((cur_x, cy1, cur_x, cy2), fill=C_BLUE, width=2)

    drift_pct = abs(cur_area - 119676) / 119676.0 * 100.0
    draw.text((1028, 838), f"当前提取面积: {cur_area:,} px (基准 119,676)  |  面积漂移: {drift_pct:.2f}% (< 0.04%)",
              font=f_m, fill=C_GREEN)
    draw.text((1028, 868), "红线: 关闭 F2-2 固定阈值在 ±65 发生过曝漏检/欠曝膨胀  |  绿线: F2-2 双峰锁定全检 PASS",
              font=get_font(14), fill=C_MUTED)


def render_ch3_right(draw, ch_frac, dx_cur, dy_cur, deg_cur):
    draw_right_header(draw, "位姿无关主轴配准：质心平移 + 主轴旋转对齐", "0.85x 门控防误报", C_BLUE, C_BLUE_LIGHT)
    f_h = get_font(17, bold=True)
    f_b = get_font(14)

    stages = [
        ("1. 原始偏移输入", f"Δ({dx_cur:+d}, {dy_cur:+d}), {deg_cur:+.1f}°", C_AMBER_BG, C_AMBER),
        ("2. 质心+主轴配准", "图像矩主轴角对齐", C_BLUE_LIGHT, C_BLUE),
        ("3. 模板差分+腐蚀", "0.85x 门控 -> OK PASS", C_GREEN_BG, C_GREEN),
    ]
    for i, (t1, t2, bg, fg) in enumerate(stages):
        sx = 1006 + i * 288
        draw_round_box(draw, (sx, 156, sx + 272, 410), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
        draw_pill(draw, sx + 14, 170, t1, get_font(14, bold=True), fg, bg, pad_x=10, pad_y=3)
        cx, cy = sx + 136, 288
        draw.line((sx + 26, cy, sx + 246, cy), fill=(226, 232, 240), width=1)
        draw.line((cx, 214, cx, 362), fill=(226, 232, 240), width=1)
        if i == 0:
            angle = math.radians(deg_cur)
            ox, oy = cx + int(dx_cur * 0.5), cy + int(dy_cur * 0.5)
            pts = [(px * math.cos(angle) - py * math.sin(angle) + ox,
                    px * math.sin(angle) + py * math.cos(angle) + oy)
                   for px, py in [(-48, -32), (48, -32), (48, 32), (-48, 32)]]
            draw.polygon(pts, outline=C_AMBER, fill=(254, 243, 199), width=3)
            draw.ellipse((ox - 12, oy - 12, ox + 12, oy + 12), fill=C_WHITE, outline=C_AMBER, width=2)
            draw.line((ox - 60 * math.cos(angle), oy - 60 * math.sin(angle),
                       ox + 60 * math.cos(angle), oy + 60 * math.sin(angle)), fill=C_RED, width=2)
        elif i == 1:
            draw.rectangle((cx - 48, cy - 32, cx + 48, cy + 32), outline=C_CYAN, width=2)
            rem_deg = deg_cur * (1.0 - smoothstep(ch_frac / 0.7))
            angle = math.radians(rem_deg)
            pts = [(px * math.cos(angle) - py * math.sin(angle) + cx,
                    px * math.sin(angle) + py * math.cos(angle) + cy)
                   for px, py in [(-48, -32), (48, -32), (48, 32), (-48, 32)]]
            draw.polygon(pts, outline=C_BLUE, width=3)
            draw.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), outline=C_BLUE, width=2)
        else:
            draw.rectangle((cx - 48, cy - 32, cx + 48, cy + 32), outline=C_GREEN, fill=(220, 252, 231), width=3)
            draw.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=C_WHITE, outline=C_GREEN, width=2)
            draw.text((cx - 38, 338), "Diff = 0.0px", font=get_font(14, bold=True), fill=C_GREEN)

        draw.text((sx + 16, 376), t2, font=f_b, fill=C_SLATE)

    draw_round_box(draw, (1006, 434, 1858, 904), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 454), "位姿配准核心算子与误报抑制机制", font=f_h, fill=C_SLATE)

    info_cards = [
        ("主轴角提取 (二阶中心矩)", "θ = 0.5 · atan2(2·μ11, μ20 - μ02)  |  当前识别: +14.0° (≥ 2.0° 触发对齐)"),
        ("双向角度试探与残差门控", "对比 θ 与 θ+180° 最小差分像素数，要求配准后残差 < 0.85 × 原始未对齐差分"),
        ("腐蚀去抖消除边沿锯齿", "3×3 腐蚀消除亚像素插值毛刺，彻底消除平移/旋转导致的 DEFECT_LOC 误报"),
        ("实测位姿容忍度", "平移 Δx∈[-40,+40], Δy∈[-30,+30], 旋转 ±25° 内 100% 稳定检出 OK · PASS"),
    ]
    for idx, (k, v) in enumerate(info_cards):
        iy = 502 + idx * 96
        draw_round_box(draw, (1028, iy, 1836, iy + 80), 8, fill=C_WHITE, outline=C_BORDER_SOFT)
        draw.text((1046, iy + 12), k, font=get_font(16, bold=True), fill=C_BLUE)
        draw.text((1046, iy + 42), v, font=get_font(15), fill=C_SLATE)


def render_ch4_right(draw, ch_frac):
    phase2 = ch_frac >= 0.50
    draw_right_header(
        draw,
        "多维几何缺料定位与物理边缘直线度 (LSD) 剔除",
        "NG · STRAIGHT_NG" if phase2 else "NG · DEFECT_LOC",
        C_RED, C_RED_BG
    )
    f_h = get_font(17, bold=True)
    f_b = get_font(15)
    f_m = get_font(15, bold=True)

    draw_round_box(draw, (1006, 156, 1858, 474), 12,
                   fill=C_RED_BG if not phase2 else (248, 250, 252),
                   outline=C_RED if not phase2 else C_BORDER_SOFT, width=2 if not phase2 else 1)
    draw.text((1028, 174), "① 缺料定位与轮廓量化超差 (16_ng_missing_corner_0.png)", font=f_h,
              fill=C_RED if not phase2 else C_SLATE)
    draw.text((1028, 210), "模板差分框定右上角缺失区 (红框标注) · 面积 109,288 px (-8.7%)", font=f_b, fill=C_SLATE)
    draw.text((1028, 240), "触发条件: min_defect_pixels >= 400 px -> 立即判定 NG · DEFECT_LOC", font=f_m, fill=C_RED)

    draw.text((1028, 288), "PLC 工业气动剔除脉冲 GPIO42 (非阻塞 80ms 高电平):", font=get_font(15, bold=True), fill=C_SLATE)
    wx1, wy1, wx2, wy2 = 1028, 322, 1834, 448
    draw.rectangle((wx1, wy1, wx2, wy2), fill=C_WHITE, outline=C_BORDER)
    pulse_x1, pulse_x2 = wx1 + 180, wx1 + 380
    base_y, high_y = wy2 - 26, wy1 + 28
    draw.line([(wx1 + 20, base_y), (pulse_x1, base_y), (pulse_x1, high_y),
               (pulse_x2, high_y), (pulse_x2, base_y), (wx2 - 20, base_y)], fill=C_RED, width=4)
    draw.text((pulse_x1 + 8, high_y - 22), "80ms HIGH (IO42 气阀剔除)", font=get_font(14, bold=True), fill=C_RED)
    draw.text((pulse_x2 + 24, wy1 + 18), "序列留证流水号: P00001 (NG 自动触发留证)", font=get_font(14, bold=True), fill=C_BLUE)
    draw.text((pulse_x2 + 24, base_y - 26), "非阻塞自动复位 · 不阻塞主循环帧率", font=get_font(14), fill=C_MUTED)

    draw_round_box(draw, (1006, 496, 1858, 904), 12,
                   fill=C_RED_BG if phase2 else (248, 250, 252),
                   outline=C_RED if phase2 else C_BORDER_SOFT, width=2 if phase2 else 1)
    draw.text((1028, 514), "② 物理边缘直线度算子 (find_lines + LSD 抗双倒角误报)", font=f_h,
              fill=C_RED if phase2 else C_SLATE)
    draw.text((1028, 550), "针对断边 / 折弯 / 啃边 (21_ng_broken_edge_0.png) 提取正交弓高最大偏离:", font=f_b, fill=C_SLATE)

    draw.text((1028, 602), "平直双倒角基准件: 残差 = 0.0 px (≤ 8.0 px -> PASS)", font=f_m, fill=C_GREEN)
    draw.rounded_rectangle((1028, 630, 1820, 656), radius=6, fill=C_WHITE, outline=C_BORDER)
    draw.rounded_rectangle((1028, 630, 1044, 656), radius=6, fill=C_GREEN)

    draw.text((1028, 684), "折弯 / 断边缺陷件: 残差 = 11.0 px (> 8.0 px -> NG · STRAIGHT_NG)", font=f_m, fill=C_RED)
    draw.rounded_rectangle((1028, 712, 1820, 738), radius=6, fill=C_WHITE, outline=C_BORDER)
    fill_w = int(792 * min(1.0, 11.0 / 13.0))
    draw.rounded_rectangle((1028, 712, 1028 + fill_w, 738), radius=6, fill=C_RED)

    tx = 1028 + int(792 * (8.0 / 13.0))
    draw.line((tx, 622, tx, 750), fill=C_SLATE, width=3)
    draw.text((tx - 58, 754), "阈值 8.0 px", font=get_font(14, bold=True), fill=C_SLATE)

    draw.text((1028, 800), "• 双倒角端点局部裁切去敏，避免传统 Hough 直线把倒角误判为断边", font=f_b, fill=C_BLUE_DARK)
    draw.text((1028, 832), "• 与缺陷定位共享 GPIO42 80ms 气动剔除与 P00002/P00007 自动存档", font=f_b, fill=C_BLUE_DARK)


def render_ch5_right(draw, ch_frac, assets):
    draw_right_header(draw, "K230 KPU TriTask INT8 多任务协同复检与 784B 侧车通信", "776.13 KB < 1.5MB", C_ORANGE, C_AMBER_BG)
    f_h = get_font(17, bold=True)
    f_b = get_font(14)
    f_m = get_font(14, bold=True)

    draw_round_box(draw, (1006, 156, 1858, 298), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 172), "MobileNetV2TriTask INT8 (nncase v2.9.0 · ResNet50 异构蒸馏)", font=f_h, fill=C_SLATE)
    specs = [
        ("体积", "776.13 KB (远低于 1536 KB 红线)"),
        ("输出头 1", "OK/NG 二分类 (100% / cos 0.9990)"),
        ("输出头 2", "5 细类 (100% / scratch 99.6%)"),
        ("输出头 3", "28×28 热图 (Pix-AUROC 0.9988)"),
    ]
    for i, (k, v) in enumerate(specs):
        col = i % 2
        row = i // 2
        draw.text((1028 + col * 420, 210 + row * 34), f"• {k}: {v}", font=f_b, fill=C_BLUE_DARK if i == 0 else C_SLATE)

    draw_round_box(draw, (1006, 318, 1420, 698), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1024, 334), "28×28 神经异常热图 (784B 量化)", font=get_font(16, bold=True), fill=C_SLATE)
    gx, gy, cell = 1054, 372, 10
    cmap = cv2.applyColorMap(np.arange(256, dtype=np.uint8).reshape(256, 1), cv2.COLORMAP_JET)[:, 0, ::-1]
    for r in range(28):
        for c in range(28):
            val = int(np.clip(assets.scratch01_hm[r, c] * 255.0, 0, 255))
            col_rgb = tuple(int(v) for v in cmap[val])
            draw.rectangle((gx + c * cell, gy + r * cell, gx + (c + 1) * cell - 1, gy + (r + 1) * cell - 1), fill=col_rgb)
    draw.text((1054, 662), "Peak = 1.000 | Scratch Conf = 99.6%", font=f_m, fill=C_ORANGE)

    draw_round_box(draw, (1440, 318, 1858, 698), 12, fill=(15, 23, 42), outline=(51, 65, 85))
    draw.text((1458, 336), "921600 bps 串口侧车流 (TC-FW-03)", font=get_font(16, bold=True), fill=(96, 165, 250))
    pkt_lines = [
        "FRAME: __PC_ARCHIVE__ (2,371 B)",
        "SEQ  : P00007 (mvtec_ng_scratch_01)",
        "AI   : NG · AI_SCRATCH (99.6%)",
        "MAP  : 28x28 uint8 -> 784 Bytes",
        "B64  : 1,048 chars lossless",
        "BOX  : (192, 188, 84, 60) orange",
        "DISK : 零写盘直传 -> _3d.json",
        f"TX   : {int(ch_frac * 100)}% 实时推送完成",
    ]
    for idx, line in enumerate(pkt_lines):
        draw.text((1458, 380 + idx * 36), line, font=get_font(14),
                  fill=(52, 211, 153) if idx in (2, 6) else (226, 232, 240))

    draw_round_box(draw, (1006, 718, 1858, 904), 12, fill=C_BLUE_LIGHT, outline=(191, 219, 254))
    draw.text((1028, 736), "几何特征 + 神经 KPU 混合复检闭环", font=f_h, fill=C_BLUE_DARK)
    draw.text((1028, 774), "• 对金属螺母划痕 (几何轮廓完整、表面局部细微刮擦)，传统 Canny/LSD 易漏检；", font=f_b, fill=C_SLATE)
    draw.text((1028, 806), "• K230 KPU 每 2 帧协同推理一次，99.6% 检出 AI_SCRATCH 并投影橙色 28×28 热区框；", font=f_b, fill=C_SLATE)
    draw.text((1028, 838), "• 784B Base64 量化热图随 921600bps 串口直达 PC 端生成 _3d.json 3D 地形数据。", font=f_b, fill=C_SLATE)


def render_ch6_right(draw, ch_frac):
    draw_right_header(draw, "HybridSafeArchive：双模自适应留证与 EIO 硬件熔断", "20-Slot Ring + EIO", C_BLUE, C_BLUE_LIGHT)
    f_h = get_font(17, bold=True)
    f_m = get_font(14, bold=True)

    phase = 0 if ch_frac < 0.38 else (1 if ch_frac < 0.70 else 2)
    tab_titles = [
        ("阶段1: 脱机 20 张环形淘汰", C_AMBER, C_AMBER_BG),
        ("阶段2: EIO 故障瞬时熔断", C_RED, C_RED_BG),
        ("阶段3: 联机零写盘恢复同步", C_GREEN, C_GREEN_BG),
    ]
    for i, (tt, fg, bg) in enumerate(tab_titles):
        tx = 1006 + i * 288
        is_cur = (i == phase)
        draw_round_box(draw, (tx, 156, tx + 276, 208), 10,
                       fill=bg if is_cur else (248, 250, 252),
                       outline=fg if is_cur else C_BORDER, width=2 if is_cur else 1)
        draw.text((tx + 14, 172), tt, font=get_font(15, bold=True), fill=fg if is_cur else C_MUTED)

    draw_round_box(draw, (1006, 228, 1858, 542), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 246), "/data/qc_archive -> /sdcard/qc_archive  |  20 张环形淘汰池 (模拟 25 连拍)", font=f_h, fill=C_SLATE)

    n_captured = min(25, 6 + int(smoothstep(ch_frac / 0.36) * 19)) if phase == 0 else 25
    evicted_upto = max(0, n_captured - 20)
    start_id = evicted_upto + 1
    for slot in range(20):
        r, c = slot // 5, slot % 5
        sx, sy = 1028 + c * 164, 290 + r * 58
        pid = start_id + slot
        active = pid <= n_captured
        is_latest = (pid == n_captured)
        fill_c = (219, 234, 254) if is_latest else ((220, 252, 231) if active else C_WHITE)
        out_c = C_BLUE if is_latest else (C_GREEN if active else C_BORDER)
        draw_round_box(draw, (sx, sy, sx + 150, sy + 46), 8, fill=fill_c, outline=out_c, width=2 if is_latest else 1)
        draw.text((sx + 12, sy + 13), f"P{pid:05d}.jpg" if active else "空闲槽位", font=f_m,
                  fill=C_BLUE_DARK if is_latest else (C_SLATE if active else C_MUTED))

    draw_round_box(draw, (1006, 564, 1420, 904), 12,
                   fill=C_RED_BG if phase == 1 else (248, 250, 252),
                   outline=C_RED if phase == 1 else C_BORDER_SOFT, width=2 if phase == 1 else 1)
    draw.text((1026, 582), "断电续号与 EIO 熔断器", font=f_h, fill=C_RED if phase == 1 else C_SLATE)
    items_l = [
        ("seq_counter.txt 持久化:", "断电重启自动续号 = P00027"),
        ("os.statvfs 容量守卫:", "低余量预警 & 自动滚动淘汰"),
        ("OSError / EIO 熔断状态:", "TRIPPED! 停止写盘保护栈" if phase == 1 else "ARMED (正常护航)"),
        ("主机画面影响:", "0 崩溃 · 稳定维持 7+ FPS"),
    ]
    for idx, (k, v) in enumerate(items_l):
        iy = 630 + idx * 66
        draw.text((1026, iy), k, font=get_font(14, bold=True), fill=C_MUTED)
        draw.text((1026, iy + 22), v, font=get_font(15, bold=True),
                  fill=C_RED if (phase == 1 and idx == 2) else C_SLATE)

    draw_round_box(draw, (1440, 564, 1858, 904), 12,
                   fill=C_GREEN_BG if phase == 2 else (248, 250, 252),
                   outline=C_GREEN if phase == 2 else C_BORDER_SOFT, width=2 if phase == 2 else 1)
    draw.text((1460, 582), "联机零写盘与增量同步", font=f_h, fill=C_GREEN if phase == 2 else C_SLATE)
    items_r = [
        ("USB 串口联机探测:", "921600 bps 握手成功" if phase == 2 else "等待 USB 主机接入..."),
        ("Flash 写盘策略:", "HostStream 零写盘直传"),
        ("增量同步 (/api/sync-board):", "P00006..P00025 + CSV 归档"),
        ("TC-FW-04 验收结果:", "ring_kept=20 · reboot_seq=27 PASS"),
    ]
    for idx, (k, v) in enumerate(items_r):
        iy = 630 + idx * 66
        draw.text((1460, iy), k, font=get_font(14, bold=True), fill=C_MUTED)
        draw.text((1460, iy + 22), v, font=get_font(15, bold=True),
                  fill=C_GREEN if phase == 2 else C_SLATE)


def render_ch7_left_3d_surface(assets, local_t):
    img = Image.new("RGB", (640, 480), (15, 21, 32))
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 640, 46), fill=ST_TOP)
    draw.line((0, 46, 640, 46), fill=ST_LINE, width=2)
    draw.text((14, 10), "Three.js 3D 神经异常地形实时仿真 (64×48)", font=get_font(19, bold=True), fill=(235, 242, 255))
    draw_badge_centered(draw, (466, 6, 630, 40), "Peak 1.000", get_font(17, bold=True), (255, 255, 255), C_ORANGE, radius=4)

    hm = assets.scratch_hm
    az = 0.65 + local_t * 0.14
    ca, sa = math.cos(az), math.sin(az)
    cmap = cv2.applyColorMap(np.arange(256, dtype=np.uint8).reshape(256, 1), cv2.COLORMAP_TURBO)[:, 0, ::-1]

    N = 28
    quads = []
    for r in range(N - 1):
        for c in range(N - 1):
            x0, y0 = (c - N / 2.0) / 14.0, (r - N / 2.0) / 14.0
            ry = x0 * sa + y0 * ca
            quads.append((ry, r, c))
    quads.sort(key=lambda q: q[0])

    def proj(r_i, c_i, z_val):
        x, y = (c_i - N / 2.0) / 14.0, (r_i - N / 2.0) / 14.0
        rx, ry = x * ca - y * sa, x * sa + y * ca
        return (320 + int(rx * 180), 305 + int(ry * 76 - z_val * 145))

    p_plane = [proj(0, 0, 0.45), proj(0, N - 1, 0.45), proj(N - 1, N - 1, 0.45), proj(N - 1, 0, 0.45)]
    draw.polygon(p_plane, outline=(239, 68, 68))

    for _, r, c in quads:
        z00, z01, z11, z10 = float(hm[r, c]), float(hm[r, c + 1]), float(hm[r + 1, c + 1]), float(hm[r + 1, c])
        ci = int(np.clip(0.25 * (z00 + z01 + z11 + z10) * 255.0, 0, 255))
        col = tuple(int(v) for v in cmap[ci])
        pts = [proj(r, c, z00), proj(r, c + 1, z01), proj(r + 1, c + 1, z11), proj(r + 1, c, z10)]
        draw.polygon(pts, fill=col, outline=(30, 41, 59))

    draw.rectangle((0, 426, 640, 480), fill=(15, 20, 30))
    draw.line((0, 426, 640, 426), fill=ST_LINE, width=2)
    draw.text((16, 440), "onnxruntime-web WASM: AI_NG · scratch (90.9% / 44.3 ms) | 告警阈值 0.45",
              font=get_font(15, bold=True), fill=(251, 191, 36))
    return img


def render_ch7_right(img, draw, ch_frac, assets):
    show_manifold = ch_frac >= 0.50
    draw_right_header(
        draw,
        "PC Web 全栈工作台：Real ONNX WASM 推理与 3D 特征流形",
        "44.3ms WASM 推理" if not show_manifold else "Pix-AUROC 0.9988",
        C_BLUE, C_BLUE_LIGHT
    )

    shot = assets.ui_manifold if show_manifold else assets.ui_livebench
    sw, sh = shot.size
    box_w, box_h = 852, 520
    sc = min(box_w / sw, box_h / sh)
    nw, nh = int(sw * sc), int(sh * sc)
    resized = shot.resize((nw, nh), Image.Resampling.LANCZOS)
    px = 1006 + (box_w - nw) // 2
    py = 152 + (box_h - nh) // 2
    draw_round_box(draw, (px - 2, py - 2, px + nw + 2, py + nh + 2), 8, outline=C_BLUE, width=2)
    img.paste(resized, (px, py))

    draw_round_box(draw, (1006, 688, 1858, 904), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    if not show_manifold:
        draw.text((1028, 706), "实测浏览器端 onnxruntime-web WASM 推理与 Three.js 3D 地形验证", font=get_font(17, bold=True), fill=C_SLATE)
        cards = [
            ("模型文件", "part_cls_tritask.onnx", C_BLUE),
            ("推理耗时", "44.3 ms (23.4 FPS)", C_GREEN),
            ("3D 峰值能量", "1.000 (90.9% NG)", C_ORANGE),
            ("热图映射", "28×28 -> 64×48 插值", C_BLUE_DARK),
        ]
    else:
        draw.text((1028, 706), "实测 3D 特征流形与 PatchCore 超球演化 + 实时固件代码审计台", font=get_font(17, bold=True), fill=C_SLATE)
        cards = [
            ("INT8 分类精度", "100.0% (5 细类全对)", C_GREEN),
            ("异常热图 AUC", "Pix-AUROC 0.9988", C_BLUE),
            ("PatchCore v4", "metal_nut +1.607", C_BLUE_DARK),
            ("控制台零报错", "0 console/page errors", C_GREEN),
        ]
    for i, (k, v, col) in enumerate(cards):
        cx = 1028 + (i % 2) * 414
        cy = 746 + (i // 2) * 72
        draw_round_box(draw, (cx, cy, cx + 394, cy + 60), 8, fill=C_WHITE, outline=C_BORDER_SOFT)
        draw.text((cx + 12, cy + 8), k, font=get_font(13, bold=True), fill=C_MUTED)
        draw.text((cx + 12, cy + 30), v, font=get_font(16, bold=True), fill=col)


def render_ch8_right(draw, ch_frac):
    draw_right_header(draw, "全栈五层 26/26 验收与 v6.0 DIV=2 3x 加速结论", "26/26 ALL PASS", C_GREEN, C_GREEN_BG)
    f_h = get_font(17, bold=True)
    f_b = get_font(14)
    f_m = get_font(15, bold=True)

    draw_round_box(draw, (1006, 156, 1858, 324), 12, fill=C_GREEN_BG, outline=C_GREEN, width=2)
    draw.text((1028, 172), "五层全栈自动化测试实测: 26 / 26 ALL PASS (0 跳过 · 0 失败)", font=get_font(18, bold=True), fill=C_GREEN)
    layers = [("L1 板端固件", "5 / 5"), ("L2 REST+WS", "9 / 9"), ("L3 E2E流", "1 / 1"), ("L4 nncase KPU", "5 / 5"), ("L5 浏览器UI", "6 / 6")]
    for i, (ln, lval) in enumerate(layers):
        lx = 1028 + i * 164
        draw_round_box(draw, (lx, 214, lx + 152, 304), 8, fill=C_WHITE, outline=C_GREEN)
        draw.text((lx + 14, 226), ln, font=get_font(14, bold=True), fill=C_SLATE)
        draw.text((lx + 14, 258), lval, font=get_font(22, bold=True), fill=C_GREEN)

    draw_round_box(draw, (1006, 344, 1858, 582), 12, fill=(248, 250, 252), outline=C_BORDER_SOFT)
    draw.text((1028, 360), "v6.0 DIV=2 (420×324) 前端引擎 3× 加速对比 (准确率均保持 100.0%)", font=f_h, fill=C_SLATE)

    prog = smoothstep(ch_frac / 0.45)
    draw.text((1028, 402), "20 样本基准集:", font=f_b, fill=C_SLATE)
    draw.rounded_rectangle((1150, 400, 1650, 422), radius=4, fill=(203, 213, 225))
    draw.text((1662, 401), "v5.0: 176.3 ms", font=f_m, fill=C_MUTED)
    w20 = int(500 * (62.2 / 176.3) * prog)
    draw.rounded_rectangle((1150, 428, 1150 + max(8, w20), 452), radius=4, fill=C_BLUE)
    draw.text((1150 + max(8, w20) + 12, 429), "v6.0: 62.2 ms (2.83× 加速 @ 100.0%)", font=f_m, fill=C_BLUE)

    draw.text((1028, 480), "8 张真实 PNG:", font=f_b, fill=C_SLATE)
    draw.rounded_rectangle((1150, 478, 1610, 500), radius=4, fill=(203, 213, 225))
    draw.text((1622, 479), "v5.0: 162.0 ms", font=f_m, fill=C_MUTED)
    w8 = int(460 * (51.5 / 162.0) * prog)
    draw.rounded_rectangle((1150, 506, 1150 + max(8, w8), 530), radius=4, fill=C_GREEN)
    draw.text((1150 + max(8, w8) + 12, 507), "v6.0: 51.5 ms (3.15× · 纯JS 40.6ms)", font=f_m, fill=C_GREEN)
    draw.text((1028, 548), "关键通信延迟: WS Ping-Pong 0.25 ms  |  /api/model-info 3.56 ms", font=f_m, fill=C_BLUE_DARK)

    draw_round_box(draw, (1006, 602, 1858, 904), 12, fill=C_BLUE_LIGHT, outline=C_BLUE, width=2)
    draw.text((1028, 620), "Uni16 16 域分域校准与开源交付套件", font=f_h, fill=C_BLUE_DARK)

    kpi_list = [
        ("Uni16 (779.12 KB)", "Raw 92.49% -> 校准 96.05% (729/759) · 5-Fold CV 93.68% · 域识别 100.0%"),
        ("混淆矩阵 (实测零误报)", "20-Sample: TP=12, TN=8, FP=0, FN=0  |  8-PNG: TP=4, TN=4, FP=0, FN=0"),
        ("局域网实时工作台", "http://10.120.57.225:8090  (手机/笔记本同网段扫码即用)"),
        ("开源代码与模型套件", "github.com/mathMing/k230d-part-inspector  (端侧固件 + 16域权重)"),
    ]
    for idx, (k, v) in enumerate(kpi_list):
        ky = 662 + idx * 58
        draw_round_box(draw, (1028, ky, 1836, ky + 48), 8, fill=C_WHITE, outline=(191, 219, 254))
        draw.text((1044, ky + 13), f"{k}:", font=get_font(15, bold=True), fill=C_BLUE)
        draw.text((1254, ky + 13), v, font=get_font(14), fill=C_SLATE)


# ---------------------------------------------------------------------------
# Main Frame Composer
# ---------------------------------------------------------------------------
def compose_frame(ch_idx, local_frame, ch_frames, ch_starts, ch_durs, total_sec, assets):
    N_i = ch_frames[ch_idx]
    ch_dur = ch_durs[ch_idx]
    local_t = local_frame / float(FPS)
    ch_frac = local_frame / float(max(1, N_i - 1))
    t_global = ch_starts[ch_idx] + local_t

    # Select first or second subtitle half cleanly synced with spoken narration
    sub_a, sub_b = SUBTITLE_PAIRS[ch_idx]
    subtitle_text = sub_a if ch_frac < 0.48 else sub_b

    img, draw = build_shell(ch_idx, t_global, local_t, ch_dur, total_sec, ch_starts, ch_durs, subtitle_text)

    if ch_idx == 0:
        if ch_frac < 0.18:
            lcd = render_st7701_hud(None, boot_progress=ch_frac / 0.18)
            telem = [
                ("KEY0 (IO34)", "BOOTING...", C_AMBER, C_AMBER_BG),
                ("MEM_FREE", "3.90 MB", C_GREEN, C_GREEN_BG),
                ("PLC GPIO42", "IDLE (0V)", C_MUTED, (241, 245, 249)),
                ("UART 921600", "HANDSHAKE", C_BLUE, C_BLUE_LIGHT),
            ]
        else:
            v = assets.vision_cache["01_ok_normal.png"]
            cal = ch_frac >= 0.40
            flash = 0.40 <= ch_frac <= 0.56
            lcd = render_st7701_hud(
                assets.parts["01_ok_normal.png"],
                edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
                is_ok=True, reason="PASS", area=119676, perim=13146, seg_cnt=4, straightness=0.0,
                tpl_ok=cal, light_comp=True, align_enabled=True, pose=(0, 0, 0.0),
                ok_cnt=1 if cal else 0, ng_cnt=0, last_code="P00001" if cal else "CALIB",
                cycle_ms=142.0, fps=7.0, flash_key0=flash
            )
            telem = [
                ("KEY0 (IO34)", "PRESSED!" if flash else ("LOCKED" if cal else "WAIT"),
                 C_GREEN if cal else C_AMBER, C_GREEN_BG if cal else C_AMBER_BG),
                ("MEM_FREE", "3.90 MB (-90%)", C_GREEN, C_GREEN_BG),
                ("PLC GPIO42", "OK (IO43 ON)", C_GREEN, C_GREEN_BG),
                ("UART 921600", "STREAM READY", C_BLUE, C_BLUE_LIGHT),
            ]
        place_left_pane(img, draw, lcd, telem)
        render_ch1_right(draw, ch_frac)

    elif ch_idx == 1:
        sweep = [
            ("06_ok_dim_65.png", -65, 119640),
            ("04_ok_dim_25.png", -25, 119676),
            ("01_ok_normal.png", 0, 119676),
            ("08_ok_bright_25.png", +25, 119636),
            ("10_ok_bright_65.png", +65, 119632),
        ]
        s_idx = min(4, int(ch_frac * 5.0))
        fname, bias_val, cur_area = sweep[s_idx]
        v = assets.vision_cache[fname]
        lcd = render_st7701_hud(
            assets.parts[fname],
            edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
            is_ok=True, reason="PASS", area=cur_area, perim=13146, seg_cnt=4, straightness=0.0,
            tpl_ok=True, light_comp=True, align_enabled=True, pose=(0, 0, 0.0),
            ok_cnt=2 + s_idx, ng_cnt=0, last_code=f"P0000{2+s_idx}",
            cycle_ms=141.5, fps=7.1, flash_key2=(ch_frac < 0.16)
        )
        telem = [
            ("KEY2 (IO0)", f"F2-2 ON ({bias_val:+d})", C_CYAN, C_BLUE_LIGHT),
            ("面积漂移", "< 0.04%", C_GREEN, C_GREEN_BG),
            ("PLC GPIO42", "IDLE (PASS)", C_GREEN, C_GREEN_BG),
            ("双峰阈值", "AUTO LOCKED", C_BLUE, C_BLUE_LIGHT),
        ]
        place_left_pane(img, draw, lcd, telem)
        render_ch2_right(draw, ch_frac, bias_val, cur_area)

    elif ch_idx == 2:
        f = smoothstep(ch_frac / 0.58)
        dx = int(round(38 * f))
        dy = int(round(-26 * f))
        deg = round(14.0 * f, 1)
        base_img = assets.parts["01_ok_normal.png"]
        M = cv2.getRotationMatrix2D((200, 150), -deg, 1.0)
        M[0, 2] += dx * 0.8
        M[1, 2] += dy * 0.8
        warped = cv2.warpAffine(base_img, M, (400, 300), borderMode=cv2.BORDER_REPLICATE)
        v = assets._analyze_part(warped)
        lcd = render_st7701_hud(
            warped,
            edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
            is_ok=True, reason="PASS", area=119652, perim=13158, seg_cnt=4, straightness=0.0,
            tpl_ok=True, light_comp=True, align_enabled=True, pose=(dx, dy, deg),
            ok_cnt=7, ng_cnt=0, last_code="P00007", cycle_ms=144.8, fps=6.9
        )
        telem = [
            ("位姿偏移", f"Δ({dx:+d},{dy:+d})", C_BLUE, C_BLUE_LIGHT),
            ("主轴倾角", f"{deg:+.1f} deg", C_BLUE, C_BLUE_LIGHT),
            ("差分门控", "0.85x PASS", C_GREEN, C_GREEN_BG),
            ("PLC GPIO42", "IDLE (PASS)", C_GREEN, C_GREEN_BG),
        ]
        place_left_pane(img, draw, lcd, telem)
        render_ch3_right(draw, ch_frac, dx, dy, deg)

    elif ch_idx == 3:
        phase2 = ch_frac >= 0.50
        if not phase2:
            v = assets.vision_cache["16_ng_missing_corner_0.png"]
            lcd = render_st7701_hud(
                assets.parts["16_ng_missing_corner_0.png"],
                edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
                defect_boxes=[(248, 64, 72, 62)],
                is_ok=False, reason="DEFECT_LOC", area=109288, perim=13280, seg_cnt=6, straightness=0.0,
                ok_cnt=7, ng_cnt=1, last_code="P00001", cycle_ms=143.2, fps=7.0
            )
            telem = [
                ("缺陷判定", "NG · DEFECT_LOC", C_RED, C_RED_BG),
                ("PLC GPIO42", "PULSE 80ms!", C_RED, C_RED_BG),
                ("留证流水号", "P00001", C_BLUE, C_BLUE_LIGHT),
                ("直线度残差", "0.0 px (OK)", C_GREEN, C_GREEN_BG),
            ]
        else:
            v = assets.vision_cache["21_ng_broken_edge_0.png"]
            lcd = render_st7701_hud(
                assets.parts["21_ng_broken_edge_0.png"],
                edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
                defect_boxes=[(140, 178, 120, 52)],
                is_ok=False, reason="STRAIGHT_NG", area=109904, perim=13410, seg_cnt=5, straightness=11.0,
                ok_cnt=7, ng_cnt=2, last_code="P00002", cycle_ms=145.1, fps=6.9
            )
            telem = [
                ("直线度算子", "11.0px > 8.0", C_RED, C_RED_BG),
                ("PLC GPIO42", "PULSE 80ms!", C_RED, C_RED_BG),
                ("抗双倒角", "LSD 0 误报", C_GREEN, C_GREEN_BG),
                ("留证流水号", "P00002", C_BLUE, C_BLUE_LIGHT),
            ]
        place_left_pane(img, draw, lcd, telem)
        render_ch4_right(draw, ch_frac)

    elif ch_idx == 4:
        lcd = render_st7701_hud(
            assets.mvtec_scratch,
            bbox=(56, 54, 588, 592), centroid=(350, 350),
            ai_boxes=[(325, 400, 200, 150, "AI:scratch")],
            is_ok=False, reason="AI_SCRATCH", area=266260, t_area=266792, perim=11660, t_perim=13146,
            circ=0.025, seg_cnt=5, t_seg=4, straightness=6.0,
            ok_cnt=7, ng_cnt=3, kpu_str="AI:scratch 99.6%", kpu_ok=False,
            storage_mode="PC_STREAM", last_code="P00007", cycle_ms=152.4, fps=6.6,
            show_heatmap_overlay=assets.scratch01_hm
        )
        telem = [
            ("KPU TriTask", "776.13 KB INT8", C_ORANGE, C_AMBER_BG),
            ("AI 细类", "SCRATCH 99.6%", C_RED, C_RED_BG),
            ("热图侧车", "784B (1048 B64)", C_BLUE, C_BLUE_LIGHT),
            ("UART 速率", "921600 bps", C_GREEN, C_GREEN_BG),
        ]
        place_left_pane(img, draw, lcd, telem)
        render_ch5_right(draw, ch_frac, assets)

    elif ch_idx == 5:
        phase = 0 if ch_frac < 0.38 else (1 if ch_frac < 0.70 else 2)
        v = assets.vision_cache["01_ok_normal.png"]
        if phase == 0:
            n_cap = min(25, 6 + int(smoothstep(ch_frac / 0.36) * 19))
            sm, lcode = "SD_RING", f"P{n_cap:05d}"
        elif phase == 1:
            sm, lcode = "OFFLINE", "EIO_SAFE"
        else:
            sm, lcode = "PC_STREAM", "P00027"
        lcd = render_st7701_hud(
            assets.parts["01_ok_normal.png"],
            edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
            is_ok=True, reason="PASS", area=119676, perim=13146, seg_cnt=4, straightness=0.0,
            ok_cnt=20, ng_cnt=5, kpu_str="AI_PASS 93%", kpu_ok=True,
            storage_mode=sm, last_code=lcode, cycle_ms=140.5, fps=7.1
        )
        telem = [
            ("留证模式", sm, C_AMBER if phase == 0 else (C_RED if phase == 1 else C_GREEN),
             C_AMBER_BG if phase == 0 else (C_RED_BG if phase == 1 else C_GREEN_BG)),
            ("环形缓冲", "20 Slots Max", C_BLUE, C_BLUE_LIGHT),
            ("断电续号", "seq=27 OK", C_GREEN, C_GREEN_BG),
            ("EIO 熔断器", "TRIPPED" if phase == 1 else "ARMED", C_RED if phase == 1 else C_GREEN, C_RED_BG if phase == 1 else C_GREEN_BG),
        ]
        place_left_pane(img, draw, lcd, telem)
        render_ch6_right(draw, ch_frac)

    elif ch_idx == 6:
        lcd = render_ch7_left_3d_surface(assets, local_t)
        telem = [
            ("Web ONNX", "WASM 44.3 ms", C_GREEN, C_GREEN_BG),
            ("3D 峰值能量", "1.000 (90.9%)", C_ORANGE, C_AMBER_BG),
            ("Pix-AUROC", "0.9988 (IoU .74)", C_BLUE, C_BLUE_LIGHT),
            ("前端零报错", "0 Errors (23 Req)", C_GREEN, C_GREEN_BG),
        ]
        place_left_pane(img, draw, lcd, telem, title="Three.js 3D 异常地形交互引擎 · 28×28 -> 64×48 实测渲染")
        render_ch7_right(img, draw, ch_frac, assets)

    else:
        v = assets.vision_cache["01_ok_normal.png"]
        lcd = render_st7701_hud(
            assets.parts["01_ok_normal.png"],
            edges_mask=v["edges"], segs=v["segs"], bbox=v["bbox"], centroid=(v["cx"], v["cy"]),
            is_ok=True, reason="PASS", area=119676, perim=13146, seg_cnt=4, straightness=0.0,
            ok_cnt=26, ng_cnt=0, kpu_str="AI_PASS 100%", kpu_ok=True,
            storage_mode="PC_STREAM", last_code="26/26", cycle_ms=51.5, fps=19.4
        )
        telem = [
            ("全栈验收", "26 / 26 PASS", C_GREEN, C_GREEN_BG),
            ("DIV=2 加速", "3.15x (51.5ms)", C_BLUE, C_BLUE_LIGHT),
            ("Uni16 校准", "96.05% (16域)", C_BLUE_DARK, C_BLUE_LIGHT),
            ("LAN 工作台", "10.120.57.225", C_GREEN, C_GREEN_BG),
        ]
        place_left_pane(img, draw, lcd, telem)
        render_ch8_right(draw, ch_frac)

    return img


def build_storyboard(frames_list, ch_starts, ch_durs, total_sec):
    """Compose a 16:7.2 (2560 x 1152) 2x4 high-DPI storyboard from 8 chapter frames."""
    SW, SH = 2560, 1152
    sb = Image.new("RGB", (SW, SH), C_BG)
    draw = ImageDraw.Draw(sb)

    draw.rectangle((0, 0, SW, 92), fill=C_WHITE)
    draw.line((0, 92, SW, 92), fill=C_BORDER, width=2)
    draw.text((40, 16), "DNK230D 零件几何特征综合质检仪 — 1080p 有声全链路仿真 8 章节故事板 (Ch.1 - Ch.8)",
              font=get_font(30, bold=True), fill=C_SLATE)
    draw.text((40, 56), f"1920×1080 @ 30fps · {total_sec:.1f}s · 同步中文语音字幕 · 双屏联动 (ST7701 640×480 HUD + PC Web 3D/WASM 工作台)",
              font=get_font(18), fill=C_BLUE)

    cols, rows = 4, 2
    margin_x, gap_x, gap_y, top_y = 36, 24, 26, 112
    card_w = (SW - 2 * margin_x - (cols - 1) * gap_x) // cols
    card_h = (SH - top_y - 30 - (rows - 1) * gap_y) // rows
    thumb_w = card_w - 20
    thumb_h = int(thumb_w * 9 / 16)

    captions = [
        "320×240 2×2池化 · MEM 3.90MB · KEY0标定",
        "F2-2 扫频(-65~+65) · 面积漂移 <0.04%",
        "Δ(+38,-26) +14.0° 主轴对齐 · 0.85×门控",
        "DEFECT_LOC & 11.0px STRAIGHT_NG + PLC",
        "TriTask INT8 776KB · AI_SCRATCH 99.6%",
        "HybridSafeArchive 20张环形 + EIO熔断",
        "ONNX WASM 44.3ms + Three.js 3D 地形",
        "26/26 PASS · DIV=2 3×加速 · Uni16 96.05%",
    ]

    for idx, frame_img in enumerate(frames_list):
        r, c = idx // cols, idx % cols
        x = margin_x + c * (card_w + gap_x)
        y = top_y + r * (card_h + gap_y)
        ch_code, ch_title = CHAPTER_TITLES[idx]
        ch_time = f"{fmt_mmss(ch_starts[idx])} - {fmt_mmss(ch_starts[idx] + ch_durs[idx])}"

        draw_round_box(draw, (x, y, x + card_w, y + card_h), 12, fill=C_WHITE, outline=C_BORDER, width=2)
        draw_pill(draw, x + 12, y + 10, f"{ch_code} · {ch_time}", get_font(15, bold=True), C_WHITE, C_BLUE, pad_x=10, pad_y=3)
        draw.text((x + 12, y + 46), ch_title, font=get_font(19, bold=True), fill=C_SLATE)

        thumb = frame_img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        tx, ty = x + 10, y + 80
        draw.rectangle((tx - 1, ty - 1, tx + thumb_w + 1, ty + thumb_h + 1), outline=C_BORDER_SOFT, width=1)
        sb.paste(thumb, (tx, ty))
        draw.text((x + 14, ty + thumb_h + 12), captions[idx], font=get_font(16, bold=True), fill=C_MUTED)

    sb.save(OUT_STORYBOARD, dpi=(300, 300))
    print(f"Saved storyboard: {OUT_STORYBOARD} ({os.path.getsize(OUT_STORYBOARD)/1024:.1f} KB)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-dir", default=None, help="Optional directory containing ch1.mp3..ch8.mp3")
    args = parser.parse_args()

    os.makedirs(DEFENSE_DIR, exist_ok=True)
    t0 = time.time()

    with tempfile.TemporaryDirectory() as tmp_dir:
        tts_dir = args.tts_dir if args.tts_dir else os.path.join(tmp_dir, "tts")
        print("Preparing synchronized Mandarin TTS narration...")
        clips = synthesize_tts_clips(tts_dir)
        full_wav, raw_durs, ch_frames, ch_durs = build_synced_audio(clips, tmp_dir)

        ch_starts = []
        acc = 0.0
        for d in ch_durs:
            ch_starts.append(acc)
            acc += d
        total_sec = acc
        total_frames = sum(ch_frames)
        print(f"Total synced duration: {total_sec:.3f}s ({total_frames} frames @ {FPS} fps)")
        print("Chapter starts (s):", [round(s, 3) for s in ch_starts])

        print("Loading repo assets...")
        assets = RepoAssets()

        sb_frames = [None] * NUM_CH
        cmd = [
            FFMPEG_BIN, "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{W}x{H}",
            "-r", str(FPS),
            "-i", "-",
            "-i", full_wav,
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
            "-crf", "24",
            "-c:a", "aac",
            "-ar", str(SAMPLE_RATE),
            "-b:a", "128k",
            "-shortest",
            "-movflags", "+faststart",
            OUT_MP4,
        ]
        print("Launching ffmpeg pipe (video + audio mux)...", flush=True)
        ffmpeg_err_path = os.path.join(tmp_dir, "ffmpeg_err.log")
        with open(ffmpeg_err_path, "wb") as err_f:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_f)

            global_idx = 0
            for ch_idx in range(NUM_CH):
                N_i = ch_frames[ch_idx]
                sb_pick = int(N_i * 0.62)
                for lf in range(N_i):
                    frame_img = compose_frame(ch_idx, lf, ch_frames, ch_starts, ch_durs, total_sec, assets)
                    if lf == sb_pick:
                        sb_frames[ch_idx] = frame_img.copy()
                    proc.stdin.write(frame_img.tobytes())
                    global_idx += 1
                    if global_idx % 300 == 0 or global_idx == total_frames:
                        print(f"  Rendered {global_idx}/{total_frames} frames ({time.time() - t0:.1f}s elapsed)", flush=True)

            proc.stdin.close()
            ret = proc.wait()
        if ret != 0:
            with open(ffmpeg_err_path, "r", encoding="utf-8", errors="ignore") as ef:
                print("FFMPEG ERROR:", ef.read())
            sys.exit(1)

        mp4_mb = os.path.getsize(OUT_MP4) / (1024 * 1024)
        print(f"Voiced MP4 encoded: {OUT_MP4} ({mp4_mb:.2f} MB, {total_sec:.2f}s) in {time.time() - t0:.1f}s")

        build_storyboard(sb_frames, ch_starts, ch_durs, total_sec)

        # Save metadata summary alongside stdout for caller verification
        meta = {
            "total_sec": round(total_sec, 3),
            "total_frames": total_frames,
            "mp4_mb": round(mp4_mb, 2),
            "ch_starts": [round(s, 3) for s in ch_starts],
            "ch_durs": [round(d, 3) for d in ch_durs],
            "ch_frames": ch_frames,
        }
        print("META_JSON:" + json.dumps(meta))


if __name__ == "__main__":
    main()
