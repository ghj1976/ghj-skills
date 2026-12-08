# -*- coding: utf-8 -*-
"""把"真的原声"画成一条示波器带（`listen` 版式用）。

为什么不是贴一张波形图：观众听 4–7 秒纯原声时，画面必须"跟着声音在走"。
这条带子的横轴是**真实音频**（`assets/besm_sound_all.wav` 的对应区间），
宽度正好铺满 1080，播放头按 beat 进度从左扫到右；已经听过的一段是亮的，
没到的是暗的（render 用 scope.png / scope_dim.png 两张切着贴）。

橙色刻度是这台机器**自己的拍**（20ms 窗 RMS 的局部极大值）——观众能数出"一拍、两拍"，
正好对上口播里"节奏一乱就是出问题"。

输出：clips/<beat_id>/scope.png      亮版（全段，1080 宽）
     clips/<beat_id>/scope_dim.png  暗版（45% 亮度）
     clips/<beat_id>/scope.json     pps / 区间 / 长度

用法：python make_scope.py [--only 01_02]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import script_data  # noqa: E402

SRC = BASE / "assets" / "besm_sound_all.wav"
OUT = BASE / "clips"
W = 1080
H = 300
CYAN = (58, 224, 240)
ORANGE = (255, 138, 61)
TOP, BOT = 40, H - 34


def onsets(y, sr, min_gap=0.20):
    """机器脉冲：20ms 窗的 RMS 局部极大值。"""
    win = int(0.02 * sr)
    n = len(y) // win
    if n < 3:
        return []
    rms = np.sqrt(np.mean(y[:n * win].reshape(n, win) ** 2, 1) + 1e-12)
    db = 20 * np.log10(rms + 1e-12)
    thr = float(np.median(db)) + 2.0
    peaks, last = [], -9.9
    for i in range(1, n - 1):
        if db[i] > db[i - 1] and db[i] >= db[i + 1] and db[i] > thr:
            t = i * 0.02
            if t - last >= min_gap:
                peaks.append(t)
                last = t
    return peaks


def draw_segment(part, sr, seg, path):
    dur = len(part) / sr
    img = Image.new("RGB", (W, H), (8, 11, 16))
    d = ImageDraw.Draw(img)
    d.rectangle([0, TOP, W, BOT], fill=(10, 14, 20))
    mid = (TOP + BOT) // 2
    d.line([(0, mid), (W, mid)], fill=(22, 34, 44), width=1)
    peak = float(np.max(np.abs(part))) or 1.0
    amp = (BOT - TOP) / 2 * 0.92 / peak

    # 峰值包络：每列取该窗的 min/max —— 真实波形
    for x in range(W):
        a = int(x * len(part) / W)
        b = max(a + 1, int((x + 1) * len(part) / W))
        s = part[a:b]
        if not len(s):
            continue
        d.line([(x, mid - float(s.max()) * amp), (x, mid - float(s.min()) * amp)],
               fill=(30, 136, 158))
    glow = img.filter(ImageFilter.GaussianBlur(3))
    img = Image.blend(img, glow, 0.40)
    d = ImageDraw.Draw(img)

    # RMS 包络（平滑，读得出"节奏在不在"）
    nb = 108
    k = max(1, len(part) // nb)
    r = np.sqrt(np.mean(part[:nb * k].reshape(nb, k) ** 2, 1) + 1e-12)
    r = r / (r.max() + 1e-9)
    for i, v in enumerate(r):
        x = int(i * W / nb)
        d.line([(x, mid - float(v) * amp * 0.82), (x, mid + float(v) * amp * 0.82)],
               fill=CYAN, width=3)

    # 每秒一格 + 相对秒数
    for k2 in range(int(dur) + 1):
        x = int(k2 * W / dur)
        if x >= W:
            continue
        d.line([(x, TOP), (x, BOT)], fill=(28, 38, 52), width=1)
        d.text((x + 6, 10), f"{k2}s", fill=(104, 118, 138))
    # 机器自己的"拍"
    for t in onsets(part, sr):
        x = int(t / dur * W)
        d.rectangle([x - 1, TOP, x + 1, TOP + 30], fill=ORANGE)
        d.polygon([(x - 7, TOP), (x + 7, TOP), (x, TOP + 11)], fill=ORANGE)
    d.line([(0, TOP), (W, TOP)], fill=(40, 52, 68), width=1)
    d.line([(0, BOT), (W, BOT)], fill=(40, 52, 68), width=1)
    img.save(path)
    ImageEnhance.Brightness(img).enhance(0.42).save(
        path.with_name("scope_dim.png"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    a = ap.parse_args()
    y, sr = sf.read(str(SRC), dtype="float32")
    if y.ndim > 1:
        y = y.mean(1)
    made = 0
    for b in script_data.flatten():
        ex = b.get("extras") or {}
        seg = (ex.get("scope") or {}).get("seg") or ex.get("seg")
        if not seg or not b.get("clip"):
            continue
        if a.only and b["clip"] != a.only:
            continue
        d = OUT / b["clip"]
        d.mkdir(parents=True, exist_ok=True)
        part = y[int(seg[0] * sr):int(seg[1] * sr)]
        draw_segment(part, sr, seg, d / "scope.png")
        (d / "scope.json").write_text(json.dumps(
            {"w": W, "seg": seg, "dur": round(len(part) / sr, 3)}, ensure_ascii=False),
            encoding="utf-8")
        print(f"{b['clip']}: scope {seg[0]:.1f}-{seg[1]:.1f}s "
              f"{len(part)/sr:.1f}s -> {d/'scope.png'}")
        made += 1
    print("共", made, "条")


if __name__ == "__main__":
    main()
