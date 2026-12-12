# -*- coding: utf-8 -*-
"""逐拍核对表：把成片按拍抽帧，**在每帧下面写这一拍的口播**，一次生成 `out/逐拍核对.png`。

为什么需要：v32/v33 两次被否都是「这一拍的画面不属于这一拍」——一次是主体用错（辞职放了时间线），
一次是**图和话错位一拍**（1:35 的「20 吨失稳」配了下一句的推进器插图）。配音、字幕、九个门禁
全 PASS，因为没有任何门禁量「这句的主语」和「这一拍的画面」是否对得上——只能人眼核。
但核的时候如果只看成片播放，一帧 3 秒，来不及；只扫缩略图，又不知道这帧配的是哪句话。
这个脚本把两者钉在一起：**帧在上、这句话在下**，一张图扫完整片。

做法：读 `out/timeline.json` 的每一拍，按 `start + min(offset, duration*0.45)` 抽一帧
（默认 +0.9s——**别取中点**：一段 4 秒的片段里可能夹着叠化，前 1.3 秒是另一个内容，
只看中点会漏掉「开头 1 秒还是上一句的画面」），拼成 4×4 的分页大图。

用法：
  python beat_sheet.py                        # 用 out/ 里唯一的 mp4
  python beat_sheet.py --video out/xxx.mp4 --cols 4 --rows 4
  python beat_sheet.py --at 1.2               # 抽帧点再往后 0.3 秒
  python beat_sheet.py --ids 04_00,04_01      # 只核改过的那几拍

核对时按 v32/v33 的三问过：
  ① 这句话的动词是谁做的、宾语是谁？图上看得见**那个**人/东西吗？
  ② 问句有没有先给答案？否定句有没有配被否定的东西？
  ③ 这一拍和上一拍/下一拍，有没有抢同一段素材、或把对方的画面拿过来？
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parent
OUT = BASE / "out"
sys.path.insert(0, str(BASE))

from ffmpeg_path import ffmpeg  # noqa: E402

CELL_W, CELL_H = 360, 640
FOOT = 90


def pick_video(explicit=None):
    if explicit:
        return Path(explicit)
    vids = sorted(OUT.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    vids = [v for v in vids if not v.name.startswith("test")]
    if not vids:
        raise SystemExit("out/ 里没有 mp4，用 --video 指定")
    return vids[0]


def get_font(size, bold=True):
    try:
        import render
        return render.font(size, bold)
    except Exception:
        from PIL import ImageFont
        return ImageFont.load_default()


def wrap(text, f, maxw, max_lines=2):
    lines, cur = [], ""
    for ch in text:
        if f.getlength(cur + ch) > maxw or ch == "\n":
            lines.append(cur)
            cur = "" if ch == "\n" else ch
            if len(lines) == max_lines:
                break
        else:
            cur += ch
    if len(lines) < max_lines and cur:
        lines.append(cur)
    if len(lines) == max_lines and f.getlength("".join(lines)) < f.getlength(text):
        last = lines[-1]
        while last and f.getlength(last + "…") > maxw:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default=None)
    ap.add_argument("--timeline", default=str(OUT / "timeline.json"))
    ap.add_argument("--at", type=float, default=0.9, help="抽帧点 = start + min(at, duration*0.45)")
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--rows", type=int, default=4)
    ap.add_argument("--ids", default=None, help="只核这些 beat，逗号分隔")
    ap.add_argument("--out", default=str(OUT / "逐拍核对"))
    a = ap.parse_args()

    tl_path = Path(a.timeline)
    if not tl_path.exists():
        raise SystemExit(f"没有 {tl_path}：先跑 build_audio_cont.py")
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    beats = tl["beats"]
    if a.ids:
        want = {x.strip() for x in a.ids.split(",") if x.strip()}
        beats = [b for b in beats if b["id"] in want]
    if not beats:
        raise SystemExit("没有要核的 beat")

    video = pick_video(a.video)
    shots = OUT / "_subjects"
    shots.mkdir(exist_ok=True)
    f_meta = get_font(19, False)
    f_text = get_font(21, False)

    for b in beats:
        t = b["start"] + min(a.at, b["duration"] * 0.45)
        p = shots / f"{b['id']}.png"
        subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{t:.2f}", "-i", str(video),
                        "-frames:v", "1", "-y", str(p)], check=True)
        print(f"{b['id']}  {b['start']:7.2f}s  {b['layout']:7s} {b['clip'] or '-':6s}"
              f"  {b['text']}")

    per = a.cols * a.rows
    pages = (len(beats) + per - 1) // per
    for pi in range(pages):
        sub = beats[pi * per:(pi + 1) * per]
        use_rows = (len(sub) + a.cols - 1) // a.cols
        sheet = Image.new("RGB", (CELL_W * a.cols, (CELL_H + FOOT) * use_rows), (10, 12, 16))
        d = ImageDraw.Draw(sheet)
        for i, b in enumerate(sub):
            im = Image.open(shots / f"{b['id']}.png").convert("RGB").resize((CELL_W, CELL_H))
            x, y = (i % a.cols) * CELL_W, (i // a.cols) * (CELL_H + FOOT)
            sheet.paste(im, (x, y))
            meta = f"{b['id']}  {b['layout']}" + (f" / {b['clip']}" if b["clip"] else "")
            d.text((x + 6, y + CELL_H + 8), meta, font=f_meta, fill=(140, 210, 255))
            for li, line in enumerate(wrap(b["text"], f_text, CELL_W - 12, 2)):
                d.text((x + 6, y + CELL_H + 34 + li * 26), line, font=f_text,
                       fill=(255, 228, 140))
        name = f"{a.out}.png" if pages == 1 else f"{a.out}_{pi + 1}.png"
        sheet.save(name)
        print(f"-> {name}")
    print(f"共 {len(beats)} 拍 / {pages} 页。核对：主语是谁、问句别先给答案、否定句别配被否定的东西。")


if __name__ == "__main__":
    main()
