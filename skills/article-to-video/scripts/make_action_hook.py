# -*- coding: utf-8 -*-
"""把「一下就没」的动作做成看得见的三段式：原速 → 慢放回放 → 收势。

**什么时候用**：用户说「开场没有那个动作 / 没打出来」而素材只有 30fps。
0.015 秒的动作在 30fps 里只有 1–2 帧，直接播就是一闪而过、慢放 4× 又像“花在飘”。
实测唯一稳定的做法是**同一段播两遍**：

  段 1  原速    —— 0.4–0.5s，观众先“感到”那一下（快，就是要快）
  段 2  慢放 2–4× —— 1.5–2.2s，回放，看清到底发生了什么
  段 3  收势    —— 0.3–1.2s，6× 左右，让画面停在“打完之后”

冲击字/白闪/抖动压在**段 2 末尾**（动作落地那一刻），不要压在段 1 ——
观众还没反应过来就闪，只会觉得是花屏。

用法（改下面 CONFIG 就能跑，不要重写成另一套）：
  cp scripts/make_action_hook.py 项目/make_action_hook.py
  # 改 CONFIG → python make_action_hook.py
  # 它会直接写 clips/<beat_id>/ 帧序列，render.py 照常读（meta.json 里带 frames/fps）

配套：先用 `action_scan.py` 找到那一对相邻帧，再回来填 SEGS。
"""
import json
import math
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ffmpeg_path import ffmpeg  # noqa: E402

# --------------------------------------------------------------------------- CONFIG
CONFIG = {
    "src": r"D:\test\sp01\32\某条素材.mp4",
    "crop": "210:262:120:208",     # w:h:x:y，只留动作 + 手/工具。烧录字幕与水印要裁掉
    "size": (560, 700),            # 输出帧尺寸；竖构图画 560×700 / 横构图 1080×608
    "beat": "00_00",               # 写到 clips/<beat>/，要和 script_data 的 beat id 一致
    # (起点, 终点, 速度倍数, 是否倒放)；速度 <1 是加速、>1 是慢放
    "segs": [
        (0.95, 1.40, 1.0, False),   # 原速
        (0.95, 1.40, 3.5, False),   # 慢放回放
        (1.40, 1.60, 6.0, False),   # 收势
    ],
    "impact_from": 1,              # 冲击落在第几段（0 开始）
    "impact_tail": 6,              # 距该段结尾多少帧
    "label": "啪！",               # 冲击字；不需要就设 None
    "sub": "0.015 秒",
    "label_xy": (250, 470),        # 冲击字左下角（在 crop 后的坐标系里）
    "burst_xy": (280, 300),        # 放射线圆心
    "accent": (255, 138, 40),
    "font_bold": r"C:\Windows\Fonts\NotoSansSC-Bold.otf",
    "font_med": r"C:\Windows\Fonts\NotoSansSC-Medium.otf",
    "shake": 7,                    # 冲击抖动像素，0 关掉
    "flash": 0.55,                 # 白闪强度，0 关掉
}
# ---------------------------------------------------------------------------


def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", size)


def build(cfg, tmp):
    tmp.mkdir(parents=True, exist_ok=True)
    for f in tmp.glob("*"):
        if f.is_file():
            f.unlink()
    outs = []
    for i, (t0, t1, sp, rev) in enumerate(cfg["segs"]):
        p = tmp / f"seg{i}.mp4"
        a, b = min(t0, t1), max(t0, t1)
        vf = (f"{'reverse,' if rev else ''}crop={cfg['crop']},setpts={sp}*PTS,"
              "minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:vsbmc=1,"
              f"scale={cfg['size'][0]}:{cfg['size'][1]}:flags=lanczos,"
              "unsharp=5:5:0.45:5:5:0")
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-ss", f"{a:.3f}",
                        "-t", f"{b - a:.3f}", "-i", cfg["src"], "-vf", vf, "-an",
                        "-r", "30", "-c:v", "libx264", "-crf", "16",
                        "-pix_fmt", "yuv420p", str(p)], check=True)
        outs.append(p)
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in outs), encoding="utf-8")
    joined = tmp / "joined.mp4"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(joined)], check=True)
    fd = tmp / "frames"
    fd.mkdir(exist_ok=True)
    for f in fd.glob("*.png"):
        f.unlink()
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(joined),
                    str(fd / "%04d.png")], check=True)
    return sorted(fd.glob("*.png"))


def main(cfg=None):
    cfg = dict(CONFIG if cfg is None else cfg)
    base = Path(__file__).resolve().parent
    tmp = base / "out" / "_action_src"
    frames = build(cfg, tmp)
    W, H = cfg["size"]
    fps = 30
    head = sum(int(round(abs(s[1] - s[0]) * s[2] * fps)) for s in cfg["segs"][:cfg["impact_from"]])
    this = cfg["segs"][cfg["impact_from"]]
    impact = head + int(round(abs(this[1] - this[0]) * this[2] * fps)) - cfg["impact_tail"]

    out = base / "clips" / cfg["beat"]
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("f_*.jpg"):
        f.unlink()

    accent = tuple(cfg["accent"])
    f_sm = font(cfg["font_med"], 46)
    for i, p in enumerate(frames):
        im = Image.open(p).convert("RGB")
        if im.size != (W, H):
            im = im.resize((W, H), Image.LANCZOS)
        dt = i - impact
        sh = cfg["shake"]
        if sh and 0 <= dt < 3:
            dx, dy = (sh, -sh + 2) if dt == 0 else ((-sh + 2, 4) if dt == 1 else (3, -2))
            im = im.transform((W, H), Image.AFFINE, (1, 0, -dx, 0, 1, -dy),
                              resample=Image.BILINEAR)
        if cfg["flash"] and 0 <= dt < 5:
            im = Image.blend(im, Image.new("RGB", (W, H), (255, 250, 240)),
                             cfg["flash"] * (1 - dt / 5.0))

        if cfg["label"] and 0 <= dt < 24:
            alpha = int(255 * (1 - dt / 24.0))
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            p_ = min(1.0, dt / 3.0)
            cx, cy = cfg["burst_xy"]
            for k in range(7):
                ang = math.radians(-160 + k * 20)
                r0, r1 = 130 + 50 * p_, 190 + 70 * p_
                d.line([(cx + r0 * math.cos(ang), cy + r0 * math.sin(ang)),
                        (cx + r1 * math.cos(ang), cy + r1 * math.sin(ang))],
                       fill=(255, 236, 200, int(210 * (1 - dt / 24.0))), width=7)
            size = int(104 + 26 * p_)
            x, y = cfg["label_xy"]
            d.text((x, y), cfg["label"], font=font(cfg["font_bold"], size),
                   fill=(255, 255, 255, alpha), stroke_width=10,
                   stroke_fill=(20, 12, 4, alpha))
            if cfg["sub"]:
                d.text((x + 6, y + size + 4), cfg["sub"], font=f_sm, fill=accent + (alpha,),
                       stroke_width=6, stroke_fill=(16, 10, 4, alpha))
            im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
        im.save(out / f"f_{i + 1:04d}.jpg", quality=90)

    n = len(frames)
    (out / "meta.json").write_text(json.dumps(
        {"frames": n, "fps": fps, "segs": cfg["segs"], "impact_frame": impact + 1},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"clips/{cfg['beat']}: {n} 帧 = {n / fps:.2f}s，冲击在第 {impact + 1} 帧")
    print("  → 跑完必须抽 6 帧看：原速段有没有动作、回放段动作清不清楚、冲击字压没压到主体")


if __name__ == "__main__":
    main()
